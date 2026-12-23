"""Actual localhost processes and MCP clients; no model request or global service mutation."""

import asyncio
import errno
import hashlib
import os
import socket
import sqlite3
import sys
from pathlib import Path

import httpx
import pytest
from fastmcp import Client

from loanreview.config import Settings
from loanreview.harness.mcp_proc import McpProcess, McpProcessError
from loanreview.harness.roles import REPO, load_all
from loanreview.store.agent_store import begin_agent_run, issue_agent_tokens, open_agent_case, revoke_agent_tokens
from loanreview.store.repository import Repository


async def test_three_start_stop_cycles_occupied_port_and_real_role_discovery(tmp_path: Path, monkeypatch) -> None:
    """ORC-R4.1 ORC-R5.3: own-process cleanup, occupied 8765, actual authenticated six-role discovery."""
    secret = "synthetic-env-secret-must-not-be-logged"
    monkeypatch.setenv("LLM_API_KEY", secret)
    monkeypatch.setenv("LLM_ENABLED", "true")
    spawn = asyncio.create_subprocess_exec

    async def checked_spawn(*args, **kwargs):
        assert Path(args[0]) == Path(sys.executable).absolute()
        assert kwargs["env"]["LLM_ENABLED"] == "false"
        assert kwargs["env"]["LLM_API_KEY"] == secret
        return await spawn(*args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", checked_spawn)
    # Hold 8765 ourselves when available; if a user service owns it, leave it alone.
    occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        try:
            occupied.bind(("127.0.0.1", 8765))
            occupied.listen()
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
        for iteration in range(3):
            home = tmp_path / f"run-{iteration}" / "lr"
            process = McpProcess(home, allowed_roots=[REPO / "data/dev/dev-001"], port=8765)
            async with process:
                assert process.port != 8765 and process.pid is not None
                async with httpx.AsyncClient(trust_env=False) as http:
                    assert (await http.get(f"{process.base_url}/health")).json() == {
                        "ok": True,
                        "service": "lr",
                        "pid": process.pid,
                    }
                repo = Repository(
                    Settings(
                        _env_file=None,
                        lr_home=home,
                        var_dir=home,
                        db_url=f"sqlite:///{process.database}",
                        data_dir=REPO / "data",
                        lr_allowed_roots=str(REPO / "data/dev/dev-001"),
                        llm_enabled=False,
                    )
                )
                case = open_agent_case(repo, REPO / "data/dev/dev-001")
                run = begin_agent_run(repo, case)
                tokens = issue_agent_tokens(repo, run.run_id)
                assert await process.check_tools(tokens) == {role: len(card.tools) for role, card in load_all().items()}
                async with Client(process.mcp_url("chief_reviewer"), auth=tokens["chief_reviewer"]) as client:
                    result = await client.call_tool("case_overview", {"case_id": case})
                    assert result.data["ok"] is True and result.data["data"]["case_id"] == case
                    denied = await client.call_tool(
                        "case_open",
                        {
                            "path": str(REPO / "data/dev/dev-002"),
                            "actor": "chief_reviewer",
                        },
                    )
                    assert denied.data["ok"] is False and denied.data["error"]["code"] == "E_INVALID"
                assert process.case_state(case)["status"] == "extracted"
                revoke_agent_tokens(repo, run.run_id)
                repo.engine.dispose()
            assert process.returncode is not None
            with pytest.raises(ProcessLookupError):
                os.kill(process.pid, 0)
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as check:
                assert check.connect_ex(("127.0.0.1", process.port)) != 0
            assert secret not in process.log_path.read_text()
            # The unrelated listener remained owned by its original process.
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as check:
                with pytest.raises(OSError) as error:
                    check.bind(("127.0.0.1", 8765))
                assert error.value.errno == errno.EADDRINUSE
    finally:
        occupied.close()


async def test_startup_timeout_reaps_only_created_process(tmp_path: Path) -> None:
    """ORC-R5.3: failed startup is bounded and reaps its own child before returning."""
    process = McpProcess(tmp_path / "lr", allowed_roots=[REPO / "data/dev"], port=0, startup_timeout=0.001)
    with pytest.raises(McpProcessError, match="时限内"):
        async with process:
            pytest.fail("A fresh Python server cannot be ready within one millisecond")
    assert process.pid is not None and process.returncode is not None
    with pytest.raises(ProcessLookupError):
        os.kill(process.pid, 0)


def test_case_state_readonly_consistent_heads_and_missing_database(tmp_path: Path, monkeypatch) -> None:
    """ORC-R5.3: SQLite mode=ro, no missing DB creation, current heads and unresolved human queue only."""
    home = tmp_path / "state with ? and #" / "lr"
    process = McpProcess(home, allowed_roots=[REPO / "data/dev"])
    assert process.case_state() is None
    assert not home.exists()
    home.mkdir(parents=True)
    with sqlite3.connect(process.database) as connection:
        connection.executescript("""
            CREATE TABLE cases(case_id TEXT, status TEXT, created_at TEXT, report_json TEXT);
            CREATE TABLE findings(finding_id TEXT, case_id TEXT, check_id TEXT, subject_key TEXT,
                                  supersedes TEXT, payload TEXT);
            CREATE TABLE human_decisions(decision_id TEXT, case_id TEXT, payload TEXT);
            CREATE TABLE human_queue(case_id TEXT, resolved_by TEXT);
            INSERT INTO cases VALUES ('case-local', 'awaiting_human', '2026-10-23', '{"verdict":"needs_human"}');
            INSERT INTO findings VALUES ('old', 'case-local', 'C-APR-002', 'case', NULL, '{"finding_id":"old"}');
            INSERT INTO findings VALUES ('new', 'case-local', 'C-APR-002', 'case', 'old', '{"finding_id":"new"}');
            INSERT INTO human_decisions VALUES ('decision-local', 'case-local', '{"action":"REQUEST_DOCS"}');
            INSERT INTO human_queue VALUES ('case-local', NULL), ('case-local', 'decision-local');
        """)
    before = hashlib.sha256(process.database.read_bytes()).hexdigest()
    original_connect = sqlite3.connect
    observed = []

    def readonly_connection(database, **kwargs):
        observed.append(database)
        assert database.endswith("?mode=ro") and kwargs["uri"] is True
        connection = original_connect(database, **kwargs)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute("UPDATE cases SET status='decided'")
        connection.rollback()
        return connection

    monkeypatch.setattr(sqlite3, "connect", readonly_connection)
    state = process.case_state("case-local")
    assert state == {
        "case_id": "case-local",
        "status": "awaiting_human",
        "pending_human": 1,
        "findings": [{"finding_id": "new"}],
        "decisions": [{"action": "REQUEST_DOCS"}],
        "report": {"verdict": "needs_human"},
    }
    assert process.case_state() == state and process.case_state("missing") is None
    assert len(observed) == 3
    assert hashlib.sha256(process.database.read_bytes()).hexdigest() == before
