"""A fake SDK drives the real scoped MCP service, staging repository and fallback."""

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlmodel import Session, select

from loanreview.mcp_server.guards import Principal
from loanreview.mcp_server.service import ReviewTools
from loanreview.rules import registry
from loanreview.schemas import CheckKind
from loanreview.store.models import RunRow, SwarmGrantRow
from loanreview.store.swarm_store import resolve, stage_repository
from loanreview.swarm import runner
from loanreview.swarm.control import TASKS
from tests.unit.test_swarm_control import graph


class FakeSDK:
    def __init__(self, repo, run_id, control, tokens, on_event, scenario):
        self.repo, self.run_id, self.control = repo, run_id, control
        self.tokens, self.on_event, self.scenario = tokens, on_event, scenario
        self.messages = []
        self.closed = 0
        self.queue = asyncio.Queue()
        self.queries = []
        self.partial_ids = set()

    async def start(self):
        if self.scenario == "start_failure":
            raise RuntimeError("private-provider-key-must-not-escape")
        assert len(set(self.tokens.values())) == 5
        assert all(resolve(self.repo, token).actor == actor for actor, token in self.tokens.items())

    async def stream(self, query):
        self.queries.append(query)
        if not query:
            yield SimpleNamespace(payload={"event_type": "team.idle"})
        else:
            if self.scenario == "timeout":
                await asyncio.Event().wait()
            if self.scenario == "forged_completion":
                yield SimpleNamespace(payload={"event_type": "task_verified", "task_id": "payment"})
                yield SimpleNamespace(payload={"event_type": "team.completed"})
                return
            assert self.control.allow_tool("chief_reviewer", "create_task", graph())
            stage = stage_repository(self.repo, self.run_id)
            for task_id, (member, _) in TASKS.items():
                tools = ReviewTools(stage, Principal(member, "dev-001", self.run_id), audit_repo=self.repo)
                owned = [s for s in registry.all_specs().values() if s.owner_role == member]
                for semantic in (False, True):
                    ids = [s.check_id for s in owned if (s.kind != CheckKind.DETERMINISTIC) == semantic]
                    if ids and not (self.scenario == "missing_coverage" and task_id == "payment"):
                        tools.rules_run("dev-001", member, ids, semantic)
                self.partial_ids.update(f.finding_id for f in stage.findings("dev-001"))
                self.control.add_usage(SimpleNamespace(input_tokens=10, output_tokens=5, total_tokens=15))
                if self.scenario == "partial_failure":
                    raise RuntimeError("private-provider-key-must-not-escape")
                if self.scenario == "budget":
                    self.control.add_usage(SimpleNamespace(input_tokens=1000, output_tokens=50, total_tokens=1050))
                await self.on_event("task_verified", {"task_id": task_id, "member_name": member})
                yield SimpleNamespace(payload={"event_type": "progress"})
            yield SimpleNamespace(payload={"event_type": "team.completed" if self.scenario == "ends" else "team.idle"})
            if self.scenario == "ends":
                return
        while True:
            yield await self.queue.get()

    async def say(self, message):
        self.messages.append(message)
        if self.scenario == "resume_failure":
            return False
        assert not self.control.allow_tool("condition_analyst", "mcp_loan-review_rules_run", {})
        await self.queue.put(SimpleNamespace(payload={"event_type": "team.idle"}))
        return True

    async def close(self):
        self.closed += 1


@pytest.fixture
async def configured(repository, monkeypatch):
    repository.settings.swarm_enabled = True
    repository.settings.llm_api_base = "http://127.0.0.1:1/v1"
    repository.settings.llm_api_key = SecretStr("fake-model-key")
    repository.settings.llm_model_main = "fake-sdk"
    repository.settings.swarm_token_budget = 1000
    made = []

    def install(scenario):
        def build(settings, case_id, run_id, control, tokens, on_event):
            sdk = FakeSDK(repository, run_id, control, tokens, on_event, scenario)
            made.append(sdk)
            return sdk
        monkeypatch.setattr(runner, "build_session", build)
    yield repository, made, install
    await runner.close_all()


def saved_run(repo, run_id):
    with Session(repo.engine) as session:
        return session.get(RunRow, run_id)


@pytest.mark.parametrize("scenario", ["success", "ends"])
async def test_atomic_commit_then_human_resume_keeps_chain_and_closes(configured, scenario):
    repo, made, install = configured
    install(scenario)
    run = repo.begin_run("dev-001", "swarm")
    await asyncio.gather(runner.execute_swarm(repo, run), runner.execute_swarm(repo, run))
    assert len(made) == 1
    assert saved_run(repo, run.run_id).mode == "swarm"
    assert saved_run(repo, run.run_id).status == "completed"
    assert saved_run(repo, run.run_id).tokens_in == 40
    history = repo.findings("dev-001", current=False)
    ids = {f.finding_id for f in history}
    assert made[0].partial_ids < ids
    # The fixed graph runs conditions before documents. Finalization preserves
    # every staged finding and appends the server's now-resolved condition.
    refreshed = [f for f in history if f.finding_id not in made[0].partial_ids]
    assert len(refreshed) == 1
    assert refreshed[0].check_id == "C-APR-002" and refreshed[0].status == "pass"
    assert refreshed[0].supersedes in made[0].partial_ids
    assert len({f.check_id for f in repo.findings("dev-001")}) == 20
    await runner.resume_case(repo, "dev-001", "裁决已保存")
    await asyncio.sleep(0.02)
    assert len(made[0].messages) == 1 and "不得再次" in made[0].messages[0]
    if scenario == "ends":
        assert made[0].queries[-1] == ""
    assert {f.finding_id for f in repo.findings("dev-001", current=False)} == ids
    await runner.close_case("dev-001")
    await runner.close_case("dev-001")
    assert made[0].closed == 1 and "dev-001" not in runner.RUNS
    assert all(resolve(repo, token) is None for token in made[0].tokens.values())


@pytest.mark.parametrize("scenario", ["start_failure", "partial_failure", "forged_completion", "missing_coverage",
                                      "budget", "timeout"])
async def test_failure_revokes_capabilities_and_falls_back_once_without_partial_chain(configured, scenario):
    repo, made, install = configured
    install(scenario)
    if scenario == "timeout":
        repo.settings.swarm_timeout_seconds = 0.03
    run = repo.begin_run("dev-001", "swarm")
    await asyncio.wait_for(runner.execute_swarm(repo, run), timeout=5)
    current = saved_run(repo, run.run_id)
    assert current.mode == "pipeline" and current.status == "completed"
    assert len({f.check_id for f in repo.findings("dev-001")}) == 20
    ids = {f.finding_id for f in repo.findings("dev-001", current=False)}
    assert not made[0].partial_ids & ids
    assert len(ids) == len(repo.findings("dev-001"))
    assert "private-provider-key" not in str(repo.events("dev-001"))
    with Session(repo.engine) as session:
        grants = session.exec(select(SwarmGrantRow).where(SwarmGrantRow.run_id == run.run_id)).all()
        assert len(grants) == 5 and all(grant.revoked for grant in grants)
    assert made[0].closed == 1
    assert "dev-001" not in runner.RUNS


async def test_resume_failure_after_commit_never_reruns_baseline(configured):
    repo, made, install = configured
    install("resume_failure")
    run = repo.begin_run("dev-001", "swarm")
    await runner.execute_swarm(repo, run)
    ids = {f.finding_id for f in repo.findings("dev-001", current=False)}
    await runner.resume_case(repo, "dev-001", "裁决完成")
    await asyncio.sleep(0.03)
    assert saved_run(repo, run.run_id).mode == "swarm"
    assert {f.finding_id for f in repo.findings("dev-001", current=False)} == ids
    assert made[0].closed == 1


async def test_unconfigured_pipeline_and_absent_human_session_are_noops(repository, monkeypatch):
    def fail(*args):
        raise AssertionError("SDK should remain uninitialized")
    monkeypatch.setattr(runner, "build_session", fail)
    run = repository.begin_run("dev-001", "swarm")
    assert run.mode == "pipeline"
    await runner.execute_swarm(repository, run)
    await runner.resume_case(repository, "dev-001", "已裁决")
    await runner.close_case("dev-001")
    assert saved_run(repository, run.run_id).status == "completed"
