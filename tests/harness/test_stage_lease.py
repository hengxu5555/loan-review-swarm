"""Single-context stages get one live role lease, never a role union."""

import asyncio
import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastmcp import Client
from sqlmodel import Session, select

from loanreview.config import Settings
from loanreview.store.agent_models import AgentAuditRow, AgentGrantRow
from loanreview.store.agent_store import begin_agent_run, open_agent_case, resolve_agent_token
from loanreview.store.repository import Repository


def repository(tmp_path):
    return Repository(Settings(_env_file=None, var_dir=tmp_path, db_url=f"sqlite:///{tmp_path}/stage.db"))


def test_stage_rotation_revokes_previous_even_when_role_repeats(tmp_path):
    from loanreview.store.agent_store import issue_agent_stage_token

    repo = repository(tmp_path)
    try:
        run = begin_agent_run(repo, open_agent_case(repo, "data/dev/dev-001"))
        old = issue_agent_stage_token(repo, run.run_id, "doc_clerk")
        assert resolve_agent_token(repo, old).actor == "doc_clerk"
        current = issue_agent_stage_token(repo, run.run_id, "condition_analyst")
        assert resolve_agent_token(repo, old) is None
        newer = issue_agent_stage_token(repo, run.run_id, "doc_clerk")
        assert newer != old and resolve_agent_token(repo, old) is None
        assert resolve_agent_token(repo, current) is None
        with Session(repo.engine) as session:
            live = session.exec(select(AgentGrantRow).where(AgentGrantRow.revoked == False)).all()  # noqa: E712
        assert len(live) == 1 and live[0].token_hash == hashlib.sha256(newer.encode()).hexdigest()
        with pytest.raises(ValueError):
            issue_agent_stage_token(repo, run.run_id, "arbitrary_actor")
    finally:
        repo.engine.dispose()


async def test_real_child_http_rechecks_queued_request_after_rotation(tmp_path):
    from loanreview.store.agent_store import issue_agent_stage_token

    repo = repository(tmp_path)
    run = begin_agent_run(repo, open_agent_case(repo, "data/dev/dev-001"))
    token = issue_agent_stage_token(repo, run.run_id, "doc_clerk")
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        port = candidate.getsockname()[1]
    env = {**os.environ, "PYTHONPATH": str(Path("src").resolve())}
    process = subprocess.Popen([sys.executable, "tests/harness/stage_http_probe.py", str(tmp_path), str(port)],
                               env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        async with httpx.AsyncClient() as http:
            for _ in range(200):
                try:
                    if (await http.get(f"http://127.0.0.1:{port}/health")).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.025)
            else:
                pytest.fail("local child server did not start")
        async with httpx.AsyncClient(timeout=10) as http:
            url = f"http://127.0.0.1:{port}/r/doc_clerk/mcp"
            headers = {"Authorization": f"Bearer {token}",
                       "Accept": "application/json, text/event-stream"}
            initialized = await http.post(url, headers=headers, json={"jsonrpc": "2.0", "id": 1,
                "method": "initialize", "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "queued-offline-probe", "version": "1"}}})
            initialized.raise_for_status()
            headers["Mcp-Session-Id"] = initialized.headers["mcp-session-id"]
            await http.post(url, headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
            (tmp_path / "pause").touch()
            request = asyncio.create_task(http.post(url, headers=headers, json={"jsonrpc": "2.0", "id": 2,
                "method": "tools/call", "params": {"name": "case_overview", "arguments": {"case_id": run.case_id}}}))
            for _ in range(200):
                if (tmp_path / "resolved").exists():
                    break
                await asyncio.sleep(0.01)
            else:
                pytest.fail("HTTP request did not pass first identity resolution")
            fresh = await asyncio.to_thread(issue_agent_stage_token, repo, run.run_id, "condition_analyst")
            (tmp_path / "release").touch()
            response = await asyncio.wait_for(request, 5)
            response.raise_for_status()
            packets = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
            envelope = packets[-1]["result"]["structuredContent"]
            assert not envelope["ok"] and envelope["error"]["code"] == "E_ACTOR"
        async with Client(f"http://127.0.0.1:{port}/r/condition_analyst/mcp", auth=fresh) as client:
            result = await client.call_tool("case_overview", {"case_id": run.case_id})
            assert result.data["ok"]
        with Session(repo.engine) as session:
            audits = session.exec(select(AgentAuditRow)).all()
        assert len(audits) == 1 and audits[0].actor == "condition_analyst"
    finally:
        (tmp_path / "release").touch()
        process.terminate()
        await asyncio.to_thread(process.wait, 10)
        repo.engine.dispose()


@pytest.mark.parametrize("invalidated", ["revoked", "expired"])
def test_completed_draft_can_rotate_only_while_host_lease_remains_live(tmp_path, invalidated):
    from loanreview.store.agent_store import issue_agent_stage_token, revoke_agent_tokens
    from loanreview.store.models import RunRow
    repo = repository(tmp_path)
    try:
        run = begin_agent_run(repo, open_agent_case(repo, "data/dev/dev-001"))
        issue_agent_stage_token(repo, run.run_id, "doc_clerk")
        with Session(repo.engine) as db:
            row = db.get(RunRow, run.run_id)
            row.status = "completed"  # Actual report_draft lifecycle.
            db.add(row)
            db.commit()
        current = issue_agent_stage_token(repo, run.run_id, "chief_reviewer")
        assert resolve_agent_token(repo, current).actor == "chief_reviewer"
        if invalidated == "revoked":
            revoke_agent_tokens(repo, run.run_id)
        else:
            with Session(repo.engine) as db:
                for grant in db.exec(select(AgentGrantRow)).all():
                    grant.expires_at = 0
                    db.add(grant)
                db.commit()
        with pytest.raises(ValueError, match="失效"):
            issue_agent_stage_token(repo, run.run_id, "chief_reviewer")
    finally:
        repo.engine.dispose()
