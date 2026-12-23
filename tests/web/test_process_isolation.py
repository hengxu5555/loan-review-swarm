"""Two actual MCP children under the Web queue; SDK model execution is explicitly injected."""

import asyncio
import os

import httpx
import pytest
from fastmcp import Client

from loanreview.harness.run_case import RunResult
from loanreview.harness.settings import Settings
from loanreview.store.agent_store import begin_agent_run, issue_agent_tokens, revoke_agent_tokens
from loanreview.web.app import create_app

from .test_core import configuration


async def test_two_web_runs_have_distinct_mcp_processes_databases_and_bearers(tmp_path, monkeypatch):
    from loanreview.web import manager as module

    alias = {
        "provider": "OpenAI",
        "api_base": "http://127.0.0.1:1/v1",
        "api_key": "synthetic-unused",
        "model": "unused",
    }
    runtime = Settings(
        _env_file=None,
        LR_MODEL_MAIN=alias,
        LR_MODEL_READER=alias,
        LR_MODEL_JUDGE=None,
        LR_MODEL_VLM=None,
        LR_TOOL_MODELS_ENABLED=False,
    )
    reached, release = asyncio.Event(), asyncio.Event()
    endpoints = []

    async def sdk_probe(case_dir, *, repo, out_dir, settings, officer):
        # This callable is a labelled test substitute, never a model-backed run.
        cid = officer.run.summary["case_id"]
        run = begin_agent_run(repo, cid)
        tokens = issue_agent_tokens(repo, run.run_id)
        async with httpx.AsyncClient(trust_env=False) as http:
            health = (await http.get(f"http://127.0.0.1:{settings.mcp_port}/health")).json()
        endpoints.append((settings, tokens, cid, health["pid"], repo.settings.db_url))
        if len(endpoints) == 2:
            reached.set()
        try:
            await release.wait()
        finally:
            revoke_agent_tokens(repo, run.run_id)
        return RunResult("awaiting_human", cid, run.run_id, "injected SDK probe, no model calls")

    async def executor(context):
        return await context.manager.real_execute(context)

    monkeypatch.setattr(module, "run_case", sdk_probe)
    app = create_app(configuration(tmp_path), runtime=runtime, executor=executor)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://testserver") as browser,
    ):
        session = (await browser.post("/api/v2/session", json={"password": "synthetic-access"})).json()
        csrf = {"X-CSRF-Token": session["csrf_token"]}
        ids = []
        for sample in ("dev-001", "dev-002"):
            response = await browser.post(
                "/api/v2/runs",
                headers=csrf,
                json={"sample_id": sample, "review_date": "2026-09-10", "mode": "team"},
            )
            assert response.status_code == 202
            ids.append(response.json()["id"])
        try:
            await asyncio.wait_for(reached.wait(), timeout=25)
            assert len({entry[0].mcp_port for entry in endpoints}) == 2
            assert len({entry[3] for entry in endpoints}) == 2
            assert len({entry[4] for entry in endpoints}) == 2
            for index, (settings, tokens, cid, _, _) in enumerate(endpoints):
                url = settings.mcp_url("chief_reviewer")
                async with Client(url, auth=tokens["chief_reviewer"]) as client:
                    own = await client.call_tool("case_overview", {"case_id": cid})
                    assert own.data["ok"] is True
                foreign = endpoints[1 - index][1]["chief_reviewer"]
                with pytest.raises(httpx.HTTPStatusError) as rejection:
                    async with Client(url, auth=foreign) as client:
                        await client.list_tools()
                assert rejection.value.response.status_code == 401
            for rid in ids:
                assert app.state.manager.runs[rid].summary["execution"] == "test_injected"
        finally:
            release.set()
    for _, _, _, pid, _ in endpoints:
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
