"""L3 lifecycle uses explicit SDK substitutes; native assembly is tested separately."""

from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlmodel import Session, select

from loanreview.config import Settings as RepoSettings
from loanreview.harness.settings import ModelAlias, Settings
from loanreview.harness.single import build_single_spec, run_member
from loanreview.harness.transport import RoleTransport
from loanreview.store.agent_models import AgentGrantRow
from loanreview.store.repository import Repository
from loanreview.swarm.control import RunControl


@pytest.fixture
def local(tmp_path):
    alias = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="offline-private", model="explicit-fake")
    settings = Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias,
                        OPENJIUWEN_HOME=tmp_path / "sdk", SWARM_CASE_TIMEOUT_S=1)
    repo = Repository(RepoSettings(_env_file=None, var_dir=tmp_path / "state",
                                  db_url=f"sqlite:///{tmp_path}/review.db", llm_enabled=False))
    return repo, settings


async def test_single_missing_configuration_does_not_open_or_seed(local, tmp_path):
    repo, settings = local
    settings.main.api_key = type(settings.main.api_key)("")
    result = await run_member("payment_reviewer", "synthetic task", Path("nonexistent"),
                              repo=repo, settings=settings, out_dir=tmp_path, seed={"secret": "no"})
    assert result.status == "not_configured" and result.scope == "single" and repo.list_cases() == []


async def test_doc_clerk_cannot_receive_truth_seed(local, tmp_path):
    repo, settings = local
    with pytest.raises(ValueError, match="不得预置"):
        await run_member("doc_clerk", "synthetic task", Path("data/dev/dev-001"),
                         repo=repo, settings=settings, out_dir=tmp_path, seed={"truth_mode": True})


async def test_real_single_spec_has_one_role_and_no_team_or_filesystem_tools(local, monkeypatch):
    from loanreview.harness.roles import ROLE_IDS

    async def no_http(*args, **kwargs):
        raise AssertionError("offline construction may not use HTTP")

    monkeypatch.setattr(httpx.AsyncClient, "send", no_http)
    _, settings = local
    transport = RoleTransport("synthetic-single", settings, {role: f"test-{role}" for role in ROLE_IDS})
    spec, context = build_single_spec(
        "payment_reviewer", settings, "synthetic-single", RunControl(100), transport, None
    )
    assert len(spec.mcps) == 1 and spec.mcps[0].server_path.endswith("/r/payment_reviewer/mcp")
    assert not spec.enable_task_loop and not spec.enable_sys_operation and not spec.enable_subagent_runtime
    agent = spec.build(context)
    names = {card.name for card in agent.ability_manager.list()}
    assert not names & {"create_task", "send_message", "member_complete_task", "bash", "read_file", "write_file"}
    await agent.cleanup_task_resources()
    await transport.close()


@pytest.mark.parametrize("behavior", ["complete", "timeout", "failure", "cleanup_failure"])
async def test_single_invokes_without_a_team_and_always_revokes(local, tmp_path, monkeypatch, behavior):
    import asyncio
    import importlib

    module = importlib.import_module("loanreview.harness.single")
    repo, settings = local
    calls = []

    class FakeSession:
        async def pre_run(self, **kwargs):
            calls.append("session_start")

        async def post_run(self):
            calls.append("session_close")

    class FakeAgent:
        card = None

        async def cleanup_task_resources(self):
            calls.append("cleanup")
            if behavior == "cleanup_failure":
                raise RuntimeError("synthetic cleanup failure")

        async def stream(self, query, session):
            assert "synthetic task" in query["query"]
            if behavior == "timeout":
                await asyncio.Event().wait()
            if behavior == "failure":
                raise ValueError("explicit substitute failure")
            yield SimpleNamespace(type="answer", payload={})

    def build(*args):
        return SimpleNamespace(build=lambda _: FakeAgent()), None

    async def preflight(settings, case_id, tokens):
        assert list(tokens) == ["payment_reviewer"]

    monkeypatch.setattr(module, "build_single_spec", build)
    monkeypatch.setattr(module, "_preflight", preflight)
    monkeypatch.setattr("openjiuwen.core.session.agent.create_agent_session", lambda **kwargs: FakeSession())
    result = await run_member("payment_reviewer", "synthetic task", Path("data/dev/dev-001"),
                              repo=repo, settings=settings, out_dir=tmp_path)
    assert result.status == ("completed" if behavior == "complete" else "failed")
    assert result.scope == "single" and not result.model_executed
    assert {"cleanup", "session_close"} <= set(calls)
    with Session(repo.engine) as session:
        assert all(row.revoked for row in session.exec(select(AgentGrantRow)).all())
