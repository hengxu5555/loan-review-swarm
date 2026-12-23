"""One actual SDK object/session, live MCP stages and no external model."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from openjiuwen.core.runner import Runner
from openjiuwen.core.single_agent.ability_manager import AbilityManager

from loanreview.config import Settings as ServiceSettings
from loanreview.harness.budget import BudgetCheckpoint
from loanreview.harness.flow_runner import FlowControl
from loanreview.harness.mcp_proc import McpProcess
from loanreview.harness.settings import ModelAlias, Settings
from loanreview.harness.single_context import SingleContextBackend, run_single_context
from loanreview.harness.stage_runtime import StageRuntime
from loanreview.harness.trajectory import Trajectory
from loanreview.store.agent_store import begin_agent_run, open_agent_case, resolve_agent_token
from loanreview.store.repository import Repository


def setup(tmp_path):
    alias = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="offline-fixture", model="offline")
    settings = Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias,
                        OPENJIUWEN_HOME=tmp_path / "sdk", SWARM_CASE_TIMEOUT_S=10)
    repo = Repository(ServiceSettings(_env_file=None, db_url=f"sqlite:///{tmp_path}/lr/review.db",
                                     var_dir=tmp_path / "lr", lr_home=tmp_path / "lr"))
    return repo, settings


async def test_live_mcp_stage_replaces_tools_revokes_old_tokens_and_denies_actor(tmp_path):
    repo, settings = setup(tmp_path)
    run = begin_agent_run(repo, open_agent_case(repo, "data/dev/dev-001"))
    control = FlowControl(settings.token_budget)
    control.usage_checkpoint = BudgetCheckpoint(repo, run.run_id, control)
    runtime = None
    try:
        async with McpProcess(tmp_path / "lr", allowed_roots=[Path("data/dev")], port=0,
                              service_settings=repo.settings) as process:
            settings.mcp_port = process.port
            runtime = StageRuntime(repo, run.case_id, run.run_id, settings, control, issuer=None, snapshotter=None)
            agent = SimpleNamespace(ability_manager=AbilityManager(owner_id="actual-sdk-owner"))
            await runtime.activate("doc_clerk", agent)
            old = runtime.token
            old_tool = Runner.resource_mgr.get_tool(agent.ability_manager.get("mcp_lr_case_overview").id)
            result = await old_tool.invoke({"case_id": run.case_id})
            assert json.loads(result["result"])["ok"]
            await runtime.activate("condition_analyst", agent)
            assert resolve_agent_token(repo, old) is None
            assert agent.ability_manager.get("mcp_lr_fields_submit") is None
            assert agent.ability_manager.get("mcp_lr_conditions_submit") is not None
            with pytest.raises(PermissionError):
                await old_tool.invoke({"case_id": run.case_id})
            current = Runner.resource_mgr.get_tool(agent.ability_manager.get("mcp_lr_case_overview").id)
            with pytest.raises(PermissionError):
                await current.invoke({"case_id": run.case_id, "actor": "chief_reviewer"})
            assert json.loads((await current.invoke({"case_id": run.case_id}))["result"])["ok"]
            await runtime.close()
            assert agent.ability_manager.list() == []
            with pytest.raises(ValueError, match="停止"):
                await runtime.activate("doc_clerk", agent)
    finally:
        if runtime:
            await runtime.close()
        repo.engine.dispose()


async def test_missing_config_does_not_open_case(tmp_path):
    repo, settings = setup(tmp_path)
    settings.main.api_key = type(settings.main.api_key)("")
    result = await run_single_context(Path("absent"), repo=repo, settings=settings, out_dir=tmp_path)
    assert result.status == "not_configured" and result.scope == "single_context"
    assert repo.list_cases() == []
    repo.engine.dispose()


async def test_actual_sdk_single_agent_and_session_are_reused_across_stages(tmp_path, monkeypatch):
    repo, settings = setup(tmp_path)
    run = begin_agent_run(repo, open_agent_case(repo, "data/dev/dev-001"))
    control = FlowControl(settings.token_budget)
    checkpoint = BudgetCheckpoint(repo, run.run_id, control)
    runtime = StageRuntime(repo, run.case_id, run.run_id, settings, control, issuer=None, snapshotter=None)
    trajectory = Trajectory(tmp_path / "trace.jsonl", [])
    backend = SingleContextBackend(repo=repo, case_id=run.case_id, run_id=run.run_id, settings=settings,
        control=control, checkpoint=checkpoint, runtime=runtime, trajectory=trajectory, officer=None, reviewers={})
    control.usage_checkpoint = backend.checkpoint_usage
    try:
        async with McpProcess(tmp_path / "lr", allowed_roots=[Path("data/dev")], port=0,
                              service_settings=repo.settings) as process:
            settings.mcp_port = process.port
            await backend._agent()  # Real SDK construction, not a fake DeepAgent class.
            agent = backend.agent
            seen = []

            async def explicit_model_substitute(query, session):
                seen.append((id(backend.agent), session.get_session_id(), query, runtime.role))
                # The temporary substitute returns only structural stage output;
                # no fake finding, extraction or business success is persisted.
                yield {"type": "answer", "payload": {"output": '{"value":"offline structural fixture"}'}}

            monkeypatch.setattr(agent, "stream", explicit_model_substitute)
            schema = {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"]}
            await backend.run("first host stage", {"label": "docs"}, schema, call_key="first")
            await backend.run("second host stage", {"label": "cond"}, schema, call_key="second")
            assert len(seen) == 2 and {item[0] for item in seen} == {id(agent)}
            assert {item[1] for item in seen} == {run.run_id}
            assert [item[3] for item in seen] == ["doc_clerk", "condition_analyst"]
            assert backend.agent is agent and backend.session.get_session_id() == run.run_id
            assert checkpoint.totals() == (0, 0)
    finally:
        await backend.aclose()
        repo.engine.dispose()


async def test_actual_sdk_stream_retains_prior_stage_messages(tmp_path, monkeypatch):
    """Only the provider is replaced; real DeepAgent/ReAct rails and session run."""
    from openjiuwen.core.foundation.llm.schema.message import UsageMetadata
    from openjiuwen.core.foundation.llm.schema.message_chunk import AssistantMessageChunk

    repo, settings = setup(tmp_path)
    run = begin_agent_run(repo, open_agent_case(repo, "data/dev/dev-001"))
    control = FlowControl(settings.token_budget)
    checkpoint = BudgetCheckpoint(repo, run.run_id, control)
    runtime = StageRuntime(repo, run.case_id, run.run_id, settings, control, issuer=None, snapshotter=None)
    backend = SingleContextBackend(repo=repo, case_id=run.case_id, run_id=run.run_id, settings=settings,
        control=control, checkpoint=checkpoint, runtime=runtime, trajectory=Trajectory(tmp_path / "history.jsonl", []),
        officer=None, reviewers={})
    control.usage_checkpoint = backend.checkpoint_usage
    seen = []

    class OfflineProvider:
        async def stream(self, **kwargs):
            seen.append((list(kwargs["messages"]), list(kwargs["tools"] or [])))
            yield AssistantMessageChunk(content='{"value":"offline response marker"}',
                usage_metadata=UsageMetadata(input_tokens=4, output_tokens=3, total_tokens=7))

    try:
        async with McpProcess(tmp_path / "lr", allowed_roots=[Path("data/dev")], port=0,
                              service_settings=repo.settings) as process:
            settings.mcp_port = process.port
            await backend._agent()
            monkeypatch.setattr(backend.agent._react_agent, "_get_llm", lambda: OfflineProvider())
            schema = {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"]}
            await backend.run("FIRST_CONTEXT_SENTINEL", {"label": "docs"}, schema, call_key="first")
            await backend.run("SECOND_CONTEXT_SENTINEL", {"label": "cond"}, schema, call_key="second")
            assert len(seen) == 2
            history = json.dumps([m.model_dump() if hasattr(m, "model_dump") else m for m in seen[1][0]])
            assert "FIRST_CONTEXT_SENTINEL" in history and "offline response marker" in history
            names = {tool.name if hasattr(tool, "name") else tool["name"] for tool in seen[1][1]}
            assert "mcp_lr_conditions_submit" in names and "mcp_lr_fields_submit" not in names
            assert checkpoint.totals() == (8, 6)  # Explicit fixture usage, not actual model spend.
    finally:
        await backend.aclose()
        repo.engine.dispose()


async def test_technical_stage_failure_sets_run_control_instead_of_human_wait(tmp_path, monkeypatch):
    repo, settings = setup(tmp_path)
    run = begin_agent_run(repo, open_agent_case(repo, "data/dev/dev-001"))
    control = FlowControl(settings.token_budget)
    checkpoint = BudgetCheckpoint(repo, run.run_id, control)
    runtime = StageRuntime(repo, run.case_id, run.run_id, settings, control, issuer=None, snapshotter=None)
    backend = SingleContextBackend(repo=repo, case_id=run.case_id, run_id=run.run_id, settings=settings,
        control=control, checkpoint=checkpoint, runtime=runtime, trajectory=Trajectory(tmp_path / "failure.jsonl", []),
        officer=None, reviewers={})
    control.usage_checkpoint = backend.checkpoint_usage
    async def reject(role, agent):
        raise ValueError("explicit local transport failure")
    monkeypatch.setattr(runtime, "activate", reject)
    try:
        with pytest.raises(ValueError):
            await backend.run("synthetic", {"label": "docs"}, {"type": "object"}, call_key="one")
        assert control.failed.is_set() and not backend.awaiting_human
    finally:
        await backend.aclose()
        repo.engine.dispose()
