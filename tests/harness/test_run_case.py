"""Explicit fake TeamAgent tests lifecycle only; never claim a real model run."""

import asyncio
import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlmodel import Session, select

from loanreview.config import Settings as RepoSettings
from loanreview.harness.officer import HumanResponse, Interaction, QueueOfficer
from loanreview.harness.run_case import run_case
from loanreview.harness.settings import ModelAlias, Settings
from loanreview.store.agent_models import AgentGrantRow
from loanreview.store.repository import Repository


@pytest.fixture
def setup(tmp_path):
    repo = Repository(
        RepoSettings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/runner.db",
            var_dir=tmp_path / "var",
            data_dir=Path("data"),
            llm_enabled=False,
        )
    )
    alias = ModelAlias(api_base="http://no-network/v1", api_key="private-test-secret", model="mock-only")
    settings = Settings(
        _env_file=None,
        LR_MODEL_MAIN=alias,
        LR_MODEL_READER=alias,
        OPENJIUWEN_HOME=tmp_path / "sdk",
        SWARM_CASE_TIMEOUT_S=1,
    )
    return repo, settings


async def test_missing_configuration_never_opens_case_or_calls_network(setup, tmp_path, monkeypatch):
    repo, settings = setup
    settings.main.api_key = type(settings.main.api_key)("")

    async def forbidden(*args, **kwargs):
        raise AssertionError("configuration failure must not call HTTP")

    monkeypatch.setattr(httpx.AsyncClient, "send", forbidden)
    result = await run_case(Path("data/dev/dev-001"), repo=repo, out_dir=tmp_path, settings=settings)
    assert result.status == "not_configured" and not result.model_executed
    assert repo.list_cases() == []


async def test_managed_missing_configuration_never_starts_process(setup, tmp_path, monkeypatch):
    runner = importlib.import_module("loanreview.harness.run_case")
    runtime = importlib.import_module("loanreview.mcp_server.__main__")
    _, settings = setup
    settings.main.api_key = type(settings.main.api_key)("")

    def forbidden():
        raise AssertionError("invalid model configuration must not open local state or spawn")

    monkeypatch.setattr(runtime, "runtime_settings", forbidden)
    result = await runner.run_local_case(Path("data/dev/dev-001"), out_dir=tmp_path, settings=settings)
    assert result.status == "not_configured" and not result.model_executed


@pytest.mark.parametrize("fails", [False, True])
async def test_managed_entry_preserves_roots_database_and_cleans_up(setup, tmp_path, monkeypatch, fails):
    runner = importlib.import_module("loanreview.harness.run_case")
    runtime = importlib.import_module("loanreview.mcp_server.__main__")
    process = importlib.import_module("loanreview.harness.mcp_proc")
    _, settings = setup
    local_home = tmp_path / "managed-state"
    allowed = Path("data/dev").resolve()
    local = RepoSettings(
        _env_file=None,
        db_url=f"sqlite:///{local_home}/review.db",
        lr_home=local_home,
        var_dir=local_home,
        lr_allowed_roots=str(allowed),
        llm_enabled=False,
    )
    lifecycle = []

    class FakeProcess:
        port = 43210

        def __init__(self, home, **options):
            assert home == local_home
            assert options["allowed_roots"] == [allowed]
            assert options["llm_enabled"] is False
            assert options["log_path"] == tmp_path / "output/mcp.log"

        async def __aenter__(self):
            lifecycle.append("start")
            return self

        async def __aexit__(self, *exc):
            lifecycle.append("close")

    async def fake_run(case_dir, *, repo, out_dir, settings, officer):
        assert Path(repo.engine.url.database) == local_home / "review.db"
        assert settings.mcp_url("chief_reviewer") == "http://127.0.0.1:43210/r/chief_reviewer/mcp"
        assert settings.lr_home == local_home
        if fails:
            raise ValueError("simulated local failure")
        return runner.RunResult("awaiting_human", message="explicit SDK substitute")

    monkeypatch.setattr(runtime, "runtime_settings", lambda: local)
    monkeypatch.setattr(process, "McpProcess", FakeProcess)
    monkeypatch.setattr(runner, "run_case", fake_run)
    result = await runner.run_local_case(
        Path("data/dev/dev-001"), out_dir=tmp_path / "output", settings=settings
    )
    assert result.status == ("failed" if fails else "awaiting_human")
    assert lifecycle == ["start", "close"]
    assert not result.model_executed


class FakeTeam:
    def __init__(self, behavior):
        self.behavior = behavior
        self.control = None
        self.started = asyncio.Event()
        self.idled = asyncio.Event()
        self.replied = asyncio.Event()
        self.resumed = []
        self.messages = []
        self.destroyed = self.disposed = self.finalized = False
        self.harness = SimpleNamespace(dispose=self.dispose)

    async def dispose(self):
        self.disposed = True

    async def destroy_team(self, force):
        assert force
        self.destroyed = True

    def add_event_listener(self, callback):
        self.event = callback

    def remove_event_listener(self, callback):
        assert self.event == callback

    async def resume_interrupt(self, value):
        self.resumed.append(value)

    async def interact(self, value):
        self.messages.append(value)
        self.replied.set()

    async def stream(self, query, session=None):
        self.session = session
        self.prompt = query["query"]
        self.started.set()
        try:
            yield SimpleNamespace(type="custom", payload={"event_type": "team.idle"})
            self.idled.set()
            if self.behavior == "dialogue":
                await self.replied.wait()
            if self.behavior in {"interaction", "dialogue"}:
                from openjiuwen.core.session.interaction.interaction import InteractionOutput
                from openjiuwen.core.single_agent.interrupt.response import ToolCallInterruptRequest

                payload = InteractionOutput(
                    id="exact-tool-call",
                    value=ToolCallInterruptRequest(
                        interrupt_id="exact-interaction",
                        tool_name="mcp_lr_report_finalize",
                        tool_call_id="exact-tool-call",
                        tool_args=json.dumps({"actor": "chief_reviewer", "case_id": "fake-case"}),
                    ),
                )
                yield SimpleNamespace(type="__interaction__", payload=payload)
                assert self.resumed
                self.control.add_usage(SimpleNamespace(input_tokens=20, output_tokens=10, total_tokens=30))
                yield SimpleNamespace(type="custom", payload={"event_type": "team.completed"})
            elif self.behavior == "budget":
                self.control.add_usage(SimpleNamespace(input_tokens=600000, output_tokens=1, total_tokens=600001))
                await asyncio.Event().wait()
            else:
                await asyncio.Event().wait()
        finally:
            self.finalized = True


def install_fake(monkeypatch, team, repo):
    runner = importlib.import_module("loanreview.harness.run_case")
    specmod = importlib.import_module("loanreview.harness.team_spec")
    store = importlib.import_module("loanreview.store.agent_store")
    finishes = []

    async def preflight(*args):
        pass

    def build(*args, **kwargs):
        team.control = kwargs["control"]
        return SimpleNamespace(build=lambda: team)

    monkeypatch.setattr(runner, "_preflight", preflight)
    monkeypatch.setattr(specmod, "build_team_spec", build)
    monkeypatch.setattr(repo, "detail", lambda _: SimpleNamespace(case=SimpleNamespace(status="drafted")))
    # This fixture mocks report lifecycle deliberately; durable coverage is
    # tested by the service suite, not inferred from the fake SDK's ending.
    monkeypatch.setattr(store, "finish_agent_run", lambda *args, **kwargs: finishes.append(kwargs))
    return finishes


@pytest.mark.parametrize("behavior", ["interaction", "dialogue"])
async def test_idle_stays_open_and_exact_interaction_decline_is_resumed(setup, tmp_path, monkeypatch, behavior):
    repo, settings = setup
    team = FakeTeam(behavior)
    finishes = install_fake(monkeypatch, team, repo)
    officer = QueueOfficer()
    if behavior == "dialogue":
        officer.say("请先补充用途说明，本回复不批准定稿")
    task = asyncio.create_task(
        run_case(Path("data/dev/dev-001"), repo=repo, out_dir=tmp_path, settings=settings, officer=officer)
    )
    request = await asyncio.wait_for(officer.requests.get(), timeout=5)
    assert team.idled.is_set() and not task.done()
    assert request.interaction_id == "exact-interaction" and request.tool_call_id == "exact-tool-call"
    with pytest.raises(ValueError):
        officer.respond(HumanResponse("wrong-id", True, "human"))
    officer.respond(HumanResponse(request.interaction_id, False, "test-officer", "拒绝测试调用"))
    result = await task
    assert result.status == "awaiting_human"
    assert team.session is not None and team.session.get_session_id() == result.run_id
    assert team.session._pre_run_done and team.session._post_run_done
    assert str(Path.cwd()) not in team.prompt and result.case_id in team.prompt
    if behavior == "dialogue":
        assert team.messages == ["请先补充用途说明，本回复不批准定稿"]
    assert team.resumed[0].raw_inputs is None
    assert team.resumed[0].user_inputs == {}
    assert team.resumed[0].interrupt_answers == {
        "exact-interaction": {"approved": False, "feedback": "拒绝测试调用"}
    }
    assert team.destroyed and team.disposed and team.finalized
    assert finishes[0]["input_tokens"] == 20 and finishes[0]["output_tokens"] == 10
    with Session(repo.engine) as session:
        assert all(row.revoked for row in session.exec(select(AgentGrantRow)).all())
    trajectory = Path(result.trajectory).read_text()
    assert "team.idle" in trajectory and "human_response" in trajectory
    assert "private-test-secret" not in trajectory and "拒绝测试调用" not in trajectory


async def test_temporary_team_exits_only_after_durable_finalization(setup, tmp_path, monkeypatch):
    """The SDK leaves a temporary team's stream open after the last idle marker."""
    from openjiuwen.agent_teams.context import get_session_id

    repo, settings = setup
    team = FakeTeam("waiting")
    finishes = install_fake(monkeypatch, team, repo)
    state = SimpleNamespace(status="drafted")
    monkeypatch.setattr(repo, "detail", lambda _: SimpleNamespace(case=state))
    previous = get_session_id()

    async def stream(inputs, session):
        try:
            assert get_session_id() == session.get_session_id()
            yield SimpleNamespace(type="message", payload={"event_type": "team.idle", "status": "decided"})
            state.status = "decided"
            yield SimpleNamespace(type="message", payload={"event_type": "team.idle"})
            await asyncio.Event().wait()
        finally:
            team.finalized = True

    monkeypatch.setattr(team, "stream", stream)
    result = await run_case(Path("data/dev/dev-001"), repo=repo, out_dir=tmp_path, settings=settings)
    assert state.status == "decided" and result.status == "completed"
    assert finishes[0]["error"] is None and team.finalized and team.destroyed and team.disposed
    assert get_session_id() == previous


async def test_dependency_failure_survives_sdk_teardown_error(setup, tmp_path, monkeypatch):
    repo, settings = setup
    team = FakeTeam("startup")
    install_fake(monkeypatch, team, repo)

    async def failed_stream(query, session=None):
        raise ModuleNotFoundError("private-startup-data", name="aiosqlite")
        yield

    async def failed_cleanup(force):
        raise AttributeError("private-cleanup-data")

    monkeypatch.setattr(team, "stream", failed_stream)
    monkeypatch.setattr(team, "destroy_team", failed_cleanup)
    result = await run_case(Path("data/dev/dev-001"), repo=repo, out_dir=tmp_path, settings=settings)
    assert result.status == "failed" and not result.model_executed and team.disposed
    assert "aiosqlite" in result.message and "回收" in result.message
    assert "private-" not in result.message
    assert "cleanup_failed" in Path(result.trajectory).read_text()


@pytest.mark.parametrize("behavior", ["budget", "timeout"])
async def test_budget_or_timeout_closes_and_revokes_without_fallback(setup, tmp_path, monkeypatch, behavior):
    repo, settings = setup
    team = FakeTeam(behavior)
    finishes = install_fake(monkeypatch, team, repo)
    result = await run_case(Path("data/dev/dev-001"), repo=repo, out_dir=tmp_path, settings=settings)
    assert result.status == "failed"
    assert finishes[0]["error"]
    assert team.destroyed and team.disposed and team.finalized
    with Session(repo.engine) as session:
        assert all(row.revoked for row in session.exec(select(AgentGrantRow)).all())


async def test_queue_officer_rejects_replay():
    officer = QueueOfficer()
    pending = asyncio.create_task(officer.confirm(Interaction("one", "tool-one", "report_finalize", {})))
    await officer.requests.get()
    officer.respond(HumanResponse("one", True, "real-human"))
    assert (await pending).approved
    with pytest.raises(ValueError):
        officer.respond(HumanResponse("one", True, "real-human"))
    with pytest.raises(ValueError):
        await officer.confirm(Interaction("one", "tool-one", "report_finalize", {}))


async def test_external_cancellation_always_revokes_grants(setup, tmp_path, monkeypatch):
    repo, settings = setup
    team = FakeTeam("waiting")
    finishes = install_fake(monkeypatch, team, repo)
    task = asyncio.create_task(run_case(Path("data/dev/dev-001"), repo=repo, out_dir=tmp_path, settings=settings))
    await team.started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert team.destroyed and team.disposed and team.finalized
    assert finishes[0]["error"]
    with Session(repo.engine) as session:
        assert all(row.revoked for row in session.exec(select(AgentGrantRow)).all())


async def test_duplicate_runner_cannot_revoke_active_run(setup, tmp_path, monkeypatch):
    from loanreview.store.agent_store import begin_agent_run, issue_agent_tokens, open_agent_case, resolve_agent_token

    repo, settings = setup
    case = open_agent_case(repo, "data/dev/dev-001")
    run = begin_agent_run(repo, case)
    existing_tokens = issue_agent_tokens(repo, run.run_id)
    team = FakeTeam("waiting")
    finishes = install_fake(monkeypatch, team, repo)
    result = await run_case(Path("data/dev/dev-001"), repo=repo, out_dir=tmp_path, settings=settings)
    assert result.status == "failed" and not team.started.is_set() and not finishes
    assert all(resolve_agent_token(repo, token) is not None for token in existing_tokens.values())
