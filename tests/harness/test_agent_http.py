"""Actual 25-tool MCP protocol over in-memory HTTP; no external service."""

import json
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from fastmcp import Client
from sqlmodel import Session, select

from loanreview.config import Settings
from loanreview.harness.roles import load_all
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.agent_server import build_server
from loanreview.mcp_server.app import build_http_app
from loanreview.schemas.tool_io import TOOL_INPUTS
from loanreview.store.agent_models import ToolConfirmationRow
from loanreview.store.agent_store import begin_agent_run, issue_agent_tokens, open_agent_case, revoke_agent_tokens
from loanreview.store.models import DecisionRow, PolicyRow
from loanreview.store.repository import Repository


@pytest.fixture
def repo(tmp_path):
    return Repository(
        Settings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/http.db",
            var_dir=tmp_path / "var",
            data_dir=Path("data"),
            llm_enabled=False,
        )
    )


async def test_static_tools_visibility_and_unconfirmed_asks_have_no_business_writes(repo):
    case = open_agent_case(repo, "data/dev/dev-001")
    run = begin_agent_run(repo, case)
    async with Client(build_server(repo, principal=AgentPrincipal("chief_reviewer", case, run.run_id))) as client:
        assert {tool.name for tool in await client.list_tools()} == set(TOOL_INPUTS)
        result = await client.call_tool("report_finalize", {"case_id": case, "actor": "chief_reviewer"})
        assert not result.data["ok"]
    async with Client(
        build_server(repo, role="doc_clerk", principal=AgentPrincipal("doc_clerk", case, run.run_id))
    ) as client:
        assert {tool.name for tool in await client.list_tools()} == set(load_all()["doc_clerk"].tools)
    with Session(repo.engine) as session:
        assert not session.exec(select(DecisionRow)).all()
        assert not session.exec(select(PolicyRow)).all()
        assert not session.exec(select(ToolConfirmationRow)).all()


async def test_real_sdk_http_roles_and_live_revocation(repo, monkeypatch):
    from mcp.client import streamable_http as module
    from openjiuwen.core.foundation.tool import McpServerConfig
    from openjiuwen.core.foundation.tool.mcp.client.streamable_http_client import StreamableHttpClient

    from loanreview.harness.settings import ModelAlias
    from loanreview.harness.settings import Settings as HarnessSettings
    from loanreview.harness.team_spec import server_id
    from loanreview.harness.transport import RoleTransport

    case = open_agent_case(repo, "data/dev/dev-001")
    run = begin_agent_run(repo, case)
    tokens = issue_agent_tokens(repo, run.run_id)
    app = build_http_app(repo)
    model = ModelAlias(api_base="http://offline/v1", api_key="offline-only", model="mock")
    settings = HarnessSettings(_env_file=None, LR_MODEL_MAIN=model, LR_MODEL_READER=model)
    runtime = RoleTransport(run.run_id, settings, tokens)

    @asynccontextmanager
    async def in_memory(url, timeout, auth):
        async with (
            httpx.AsyncClient(transport=httpx.ASGITransport(app), auth=auth, timeout=timeout) as http,
            module.streamable_http_client(url, http_client=http) as streams,
        ):
            yield streams

    monkeypatch.setattr(module, "streamablehttp_client", in_memory)
    await runtime.register()
    try:
        async with app.router.lifespan_context(app):
            for role, card in load_all().items():
                client = StreamableHttpClient(
                    McpServerConfig(
                        server_name="lr",
                        server_path=settings.mcp_url(role),
                        server_id=server_id(run.run_id, role),
                        client_type="streamable-http",
                    )
                )
                try:
                    assert await client.connect(timeout=5)
                    listed = await client.list_tools()
                    assert {tool.name for tool in listed} == set(card.tools)
                    result = json.loads(await client.call_tool("case_overview", {"case_id": case}))
                    assert result["ok"]
                    foreign = json.loads(await client.call_tool("case_overview", {"case_id": "foreign"}))
                    assert not foreign["ok"] and foreign["error"]["code"] == "E_ACTOR"
                    if role == "payment_reviewer":
                        revoke_agent_tokens(repo, run.run_id)
                        # SDK 0.1.22 raises transport failures. Its raw client
                        # has no default call deadline; the harness ability
                        # manager supplies one in normal agent execution.
                        with pytest.raises(TimeoutError):
                            await client.call_tool("case_overview", {"case_id": case}, timeout=0.5)
                finally:
                    await client.disconnect()
    finally:
        await runtime.close()


async def test_http_nonce_uses_original_arguments_and_cannot_replay(repo, monkeypatch):
    from mcp.client import streamable_http as module
    from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall
    from openjiuwen.core.foundation.tool import McpServerConfig
    from openjiuwen.core.foundation.tool.mcp.client.streamable_http_client import StreamableHttpClient

    from loanreview.harness.settings import ModelAlias
    from loanreview.harness.settings import Settings as HarnessSettings
    from loanreview.harness.team_spec import server_id
    from loanreview.harness.transport import RoleTransport
    from loanreview.mcp_server.agent_service import AgentReviewService
    from loanreview.mcp_server.confirmations import (
        consume_tool_confirmation,
        issue_tool_confirmation,
        snapshot_tool_confirmation,
    )
    from loanreview.mcp_server.envelope import AgentToolError

    case = open_agent_case(repo, "data/dev/dev-001")
    run = begin_agent_run(repo, case)
    tokens = issue_agent_tokens(repo, run.run_id)
    principal = AgentPrincipal("chief_reviewer", case, run.run_id)
    calls = []

    # Deliberately replace business execution only. This test proves real SDK
    # auth -> HTTP -> raw call -> durable nonce consumer, not report completion.
    def consume_only(self, tool, args, *, principal, confirmation_nonce=None, raw_args=None):
        try:
            approved = consume_tool_confirmation(repo, confirmation_nonce, principal, tool, raw_args)
        except AgentToolError:
            return {"ok": False}
        calls.append((raw_args, approved.interaction_id))
        return {"ok": True}

    monkeypatch.setattr(AgentReviewService, "dispatch", consume_only)
    app = build_http_app(repo)
    model = ModelAlias(api_base="http://offline/v1", api_key="offline-only", model="mock")
    settings = HarnessSettings(_env_file=None, LR_MODEL_MAIN=model, LR_MODEL_READER=model)
    runtime = RoleTransport(
        run.run_id,
        settings,
        tokens,
        issuer=lambda rid, role, tool, args, iid, sha: issue_tool_confirmation(
            repo, principal, tool, args, iid, expected_resource_sha=sha
        ),
        snapshotter=lambda rid, role, tool, args: snapshot_tool_confirmation(repo, principal, tool, args),
    )

    @asynccontextmanager
    async def in_memory(url, timeout, auth):
        async with (
            httpx.AsyncClient(transport=httpx.ASGITransport(app), auth=auth, timeout=timeout) as http,
            module.streamable_http_client(url, http_client=http) as streams,
        ):
            yield streams

    monkeypatch.setattr(module, "streamablehttp_client", in_memory)
    args = {"case_id": case, "actor": "chief_reviewer"}
    call = ToolCall(
        type="function", id="human-confirmed-call", name="mcp_lr_report_finalize", arguments=json.dumps(args)
    )
    runtime.confirmation.prepare(call)
    runtime.confirmation.authorize(call)
    await runtime.register()
    try:
        async with app.router.lifespan_context(app):
            client = StreamableHttpClient(
                McpServerConfig(
                    server_name="lr",
                    server_path=settings.mcp_url("chief_reviewer"),
                    server_id=server_id(run.run_id, "chief_reviewer"),
                    client_type="streamable-http",
                )
            )
            try:
                assert await client.connect(timeout=5)
                assert json.loads(await client.call_tool("report_finalize", args))["ok"]
                assert not json.loads(await client.call_tool("report_finalize", args))["ok"]
                assert calls == [(args, "human-confirmed-call")]
            finally:
                await client.disconnect()
    finally:
        await runtime.close()
