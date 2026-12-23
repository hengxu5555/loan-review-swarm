"""Explicit fake SDK, real synthetic tools/DB and Web confirmations; no model calls."""

import asyncio
import importlib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlmodel import Session, select

from loanreview.harness.officer import HumanResponse, QueueOfficer
from loanreview.harness.roles import load_all
from loanreview.harness.settings import ModelAlias, Settings
from loanreview.harness.team_prompt import build_team_prompt
from loanreview.store.agent_models import AgentGrantRow, ToolConfirmationRow
from loanreview.store.models import RunRow
from loanreview.web.config import WebSettings
from loanreview.web.contracts import Confirm
from loanreview.web.manager import Manager, Run, WebOfficer
from tests.integration.test_agent_service import classify_and_submit_missing, invoke, make_case, run_all


class FakeTeam:
    def __init__(self, context, boundary, *, draft=True, admission=True):
        self.context, self.boundary = context, boundary
        self.draft, self.admission = draft, admission
        self.resumed = []
        self.closed = self.disposed = False
        self.harness = SimpleNamespace(dispose=self.dispose)

    def add_event_listener(self, callback):
        self.listener = callback

    def remove_event_listener(self, callback):
        assert callback == self.listener

    async def destroy_team(self, force):
        assert force
        self.closed = True

    async def dispose(self):
        self.disposed = True

    async def resume_interrupt(self, value):
        from openjiuwen.agent_teams.interaction.payload import DeliverResult

        self.resumed.append(value)
        return DeliverResult.success() if self.admission else DeliverResult.failure("interrupt_resume_busy")

    async def interact(self, message):
        raise AssertionError("This fixture must not turn a Web handoff into an SDK reply")

    async def stream(self, inputs, session):
        _, cid, _, _ = self.context
        if self.draft:
            classify_and_submit_missing(self.context)
            run_all(self.context)
            invoke(self.context, "report_draft", case_id=cid, actor="chief_reviewer", summary="合成负向交接用例")
        if self.boundary == "silent":
            await asyncio.Event().wait()
        if self.boundary == "ask":
            yield SimpleNamespace(type="__interaction__", payload={"id": "tool-call", "value": {
                "interrupt_id": "sdk-interrupt", "tool_call_id": "tool-call",
                "tool_name": "mcp_lr_report_finalize",
                "tool_args": {"case_id": cid, "actor": "chief_reviewer"},
            }})
            if self.resumed:
                return
        else:
            yield SimpleNamespace(type="custom", payload={"event_type": "team.idle"})
        await asyncio.Event().wait()


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENJIUWEN_HOME", str(tmp_path / "sdk"))

    async def no_network(*args, **kwargs):
        raise AssertionError("Only explicitly injected SDK execution is allowed")

    monkeypatch.setattr(httpx.AsyncClient, "send", no_network)
    # Import cold SDK dependencies outside this fixture's one-second model deadline.
    importlib.import_module("loanreview.harness.evolution")
    context = make_case(tmp_path)
    alias = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="test", model="offline")
    settings = Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias,
                        OPENJIUWEN_HOME=tmp_path / "sdk", LR_HOME=tmp_path / "state", SWARM_CASE_TIMEOUT_S=1)
    manager = Manager(WebSettings(_env_file=None, home=tmp_path / "web"), runtime=None)
    repo, cid, row, _ = context
    run = Run("test-owner", tmp_path / "web/run", {
        "id": "test-web-run", "case_id": cid, "sdk_run_id": row.run_id, "status": "running",
        "execution": "test_injected", "model_executed": False,
    }, {}, repo=repo)
    run.home.mkdir()
    officer = WebOfficer(manager, run)
    return context, settings, manager, run, officer


async def execute(setup, monkeypatch, tmp_path, *, boundary="idle", draft=True, officer=None, admission=True):
    context, settings, _, _, web_officer = setup
    runner = importlib.import_module("loanreview.harness.run_case")
    specmod = importlib.import_module("loanreview.harness.team_spec")
    team = FakeTeam(context, boundary, draft=draft, admission=admission)

    async def preflight(*args):
        pass

    monkeypatch.setattr(runner, "_preflight", preflight)
    monkeypatch.setattr(runner, "open_agent_case", lambda *args: context[1])
    monkeypatch.setattr(specmod, "build_team_spec", lambda *args, **kwargs: SimpleNamespace(build=lambda: team))
    result = await runner.run_case(tmp_path / "materials", repo=context[0], out_dir=tmp_path / "output",
                                   settings=settings, officer=web_officer if officer is None else officer)
    return result, team


@pytest.mark.parametrize("boundary", ["idle", "ask"])
async def test_complete_draft_hands_off_to_web_without_reusing_sdk_confirmation(setup, monkeypatch, tmp_path, boundary):
    context, _, _, web_run, officer = setup

    async def forbidden_generation(*args):
        raise AssertionError("Web handoff must not spend additional model budget on method evolution")

    evolution = importlib.import_module("loanreview.harness.evolution")
    monkeypatch.setattr(evolution.AgentEvolutionBridge, "generate_pending", forbidden_generation)
    result, team = await execute(setup, monkeypatch, tmp_path, boundary=boundary)
    assert result.status == "awaiting_human"
    assert officer.handoff_complete_draft is True
    assert not web_run.pending and not team.resumed
    assert team.closed and team.disposed
    with Session(context[0].engine) as session:
        assert session.get(RunRow, result.run_id).status == "completed"
        assert all(row.revoked for row in session.exec(select(AgentGrantRow)).all())
        assert session.exec(select(ToolConfirmationRow)).all() == []
    assert context[0].detail(context[1]).case.status == "awaiting_human"
    assert "human_handoff" in Path(result.trajectory).read_text()


@pytest.mark.parametrize("draft,boundary", [(False, "idle"), (True, "silent")])
async def test_missing_draft_or_expired_model_deadline_cannot_be_relabelled_handoff(
    setup, monkeypatch, tmp_path, draft, boundary,
):
    result, team = await execute(setup, monkeypatch, tmp_path, boundary=boundary, draft=draft)
    assert result.status == "failed" and team.closed
    with Session(setup[0][0].engine) as session:
        assert session.get(RunRow, result.run_id).status == "failed"
    assert "human_handoff" not in Path(result.trajectory).read_text()


async def test_stale_draft_is_not_a_web_handoff(setup, monkeypatch, tmp_path):
    from loanreview.mcp_server.agent_service import AgentReviewService, AgentToolError

    original = AgentReviewService._ensure_current
    calls = 0

    def stale_after_draft(self, case_id):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise AgentToolError("E_DEPENDENCY", "Synthetic stale finding", "Refresh its owner")
        return original(self, case_id)

    monkeypatch.setattr(AgentReviewService, "_ensure_current", stale_after_draft)
    result, _ = await execute(setup, monkeypatch, tmp_path)
    assert result.status == "failed" and calls > 1
    assert "human_handoff" not in Path(result.trajectory).read_text()


async def test_foreign_ask_is_not_relabelled_as_successful_handoff(setup, monkeypatch, tmp_path):
    runner = importlib.import_module("loanreview.harness.run_case")
    original = runner._interaction

    def foreign(chunk):
        request = original(chunk)
        return replace(request, arguments={**request.arguments, "case_id": "other-case"})

    monkeypatch.setattr(runner, "_interaction", foreign)
    result, team = await execute(setup, monkeypatch, tmp_path, boundary="ask")
    assert result.status == "failed" and not team.resumed
    assert "human_handoff" not in Path(result.trajectory).read_text()


@pytest.mark.parametrize("admission", [True, False])
async def test_non_web_officer_retains_exact_sdk_confirmation_and_rejects_failed_admission(
    setup, monkeypatch, tmp_path, admission,
):
    officer = QueueOfficer()
    task = asyncio.create_task(execute(setup, monkeypatch, tmp_path, boundary="ask",
                                      officer=officer, admission=admission))
    request = await asyncio.wait_for(officer.requests.get(), 5)
    assert request.interaction_id == "sdk-interrupt" and not task.done()
    officer.respond(HumanResponse(request.interaction_id, False, "合成协议测试审核员", "明确拒绝"))
    result, team = await task
    assert result.status == ("awaiting_human" if admission else "failed")
    assert team.resumed[0].interrupt_answers == {"sdk-interrupt": {"approved": False, "feedback": "明确拒绝"}}
    if not admission:
        assert "未接纳" in result.message


async def confirm(manager, run, tool, args):
    pending = manager.challenge(run, tool, args)
    view = pending.view
    assert view["id"].startswith("web-") and view["source"] == "web"
    await manager.confirm(run, view["id"], Confirm(
        approved=True, reviewer="合成协议测试审核员",
        args_sha=view["args_sha"], resource_version=view["resource_version"],
    ))


async def test_handoff_can_be_adjudicated_and_finalized_through_fresh_web_confirmations(setup, monkeypatch, tmp_path):
    context, _, manager, web_run, _ = setup
    result, _ = await execute(setup, monkeypatch, tmp_path, boundary="ask")
    assert result.status == "awaiting_human"
    repo, cid, _, _ = context
    for finding in repo.findings(cid):
        if finding.status.value == "needs_human":
            await confirm(manager, web_run, "decision_record", {
                "finding_id": finding.finding_id, "action": "REQUEST_DOCS", "comment": "合成测试明确要求补件",
            })
    invoke(context, "report_draft", case_id=cid, actor="chief_reviewer", summary="合成测试逐项裁决后的意见书")
    await confirm(manager, web_run, "report_finalize", {})
    assert repo.detail(cid).case.status == "decided"
    assert repo.report(cid).summary == "合成测试逐项裁决后的意见书"
    assert web_run.summary["status"] == "completed"
    assert all(p.used for p in web_run.pending.values())
    assert not web_run.summary["model_executed"]


def test_team_chief_creates_complete_draft_before_asking_for_decisions():
    prompt = build_team_prompt(load_all()["chief_reviewer"])
    workflow = prompt.split("# 工作步骤", 1)[1].split("# 边界", 1)[0]
    assert workflow.index("report_draft") < workflow.index("《协议 P5》") < workflow.index("decision_record")
    assert "20 项" in prompt and "C-APR-002" in prompt
    assert "不得把旧 SDK 中断当作 Web 授权" in prompt
    assert "完整草稿不等于裁决或定稿" in prompt
