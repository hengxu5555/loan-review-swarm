"""Real pinned SDK optimizer/staging with an explicit offline model substitute."""

import json
import sys
from types import SimpleNamespace

import httpx
import pytest
from openjiuwen.agent_teams.schema.events import TaskRevisionRequestedEvent, TaskVerifiedEvent, TeamEvent
from openjiuwen.core.foundation.llm import Model

from loanreview.config import Settings as RepoSettings
from loanreview.docs.service import DocFieldService
from loanreview.harness.evolution import ROLE_SKILLS, TASKS, AgentEvolutionBridge, experience_prompt
from loanreview.harness.experience_cli import main as review_cli
from loanreview.harness.roles import REPO
from loanreview.harness.settings import ModelAlias, Settings
from loanreview.schemas import Finding, FindingStatus, Producer, Severity
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.db import transaction
from loanreview.store.finding_repo import append_finding
from loanreview.store.models import RunRow
from loanreview.store.repository import Repository
from loanreview.swarm.control import RunControl

PATCH = {
    "section": "Troubleshooting",
    "action": "append",
    "target": "body",
    "content": "核对账户差异时并列引用交易对手双方原文，并记录未核验项。",
}


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    async def reject(*args, **kwargs):
        raise AssertionError("offline test must not perform network requests")

    monkeypatch.setattr(httpx.AsyncClient, "send", reject)


@pytest.fixture
def agent_repo(tmp_path):
    home = tmp_path / "lr"
    home.mkdir()
    repo = Repository(
        RepoSettings(
            _env_file=None,
            var_dir=home,
            db_url=f"sqlite:///{home}/review.db",
            data_dir=REPO / "data",
            llm_enabled=False,
        )
    )
    case = open_agent_case(repo, REPO / "data/dev/dev-001")
    run = begin_agent_run(repo, case)
    finding = Finding(
        case_id=case,
        check_id="C-USE-002",
        status=FindingStatus.NEEDS_HUMAN,
        severity=Severity.MAJOR,
        title="synthetic协议夹具",
        message="合成支付用途待人工核验",
        producer=Producer(kind="semantic", name="payment_reviewer"),
    )
    with transaction(repo.engine) as session:
        append_finding(session, finding, run.run_id)
    return repo, run, home


def settings(*, enabled=True):
    alias = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="offline-synthetic-key", model="mock")
    return Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias, LR_SKILL_EVOLUTION_ENABLED=enabled)


def reviewed_bridge(tmp_path, *, enabled=True, task_id="payment"):
    control = RunControl(1000, created=True, tokens_in=10, tokens_out=5)
    bridge = AgentEvolutionBridge(settings(enabled=enabled), tmp_path, control)
    event = TaskRevisionRequestedEvent(
        team_name="synthetic-team",
        member_name=TASKS[task_id]["assignee"],
        task_id=task_id,
        feedback="拒收后核对原文再提交" if task_id == "docs" else "需要并列引用付款双方原文",
    )
    bridge.observe(TeamEvent.TASK_REVISION_REQUESTED, event.model_dump())
    for task_id, task in TASKS.items():
        completed = TaskVerifiedEvent(team_name="synthetic-team", member_name=task["assignee"], task_id=task_id)
        bridge.observe(TeamEvent.TASK_VERIFIED, completed.model_dump())
    return bridge


def mock_model(monkeypatch, patch=PATCH, usage=True):
    calls = []

    async def invoke(self, *args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            content=json.dumps([patch]),
            usage_metadata=SimpleNamespace(input_tokens=25, output_tokens=10, total_tokens=35) if usage else None,
        )

    monkeypatch.setattr(Model, "invoke", invoke)
    return calls


async def test_sdk_stage_manual_review_and_frozen_next_run(agent_repo, tmp_path, monkeypatch):
    """SKL-R4.1 SYS-R4.1: actual SDK method draft waits for human approval and only a later frozen run uses it."""
    repo, run, home = agent_repo
    calls = mock_model(monkeypatch)
    bridge = reviewed_bridge(tmp_path / "sdk")
    assert set(ROLE_SKILLS.values()) == {
        "lr-chief",
        "lr-doc-clerk",
        "lr-condition",
        "lr-completeness",
        "lr-contract",
        "lr-payment",
    }
    baseline = {p: p.read_bytes() for p in (REPO / "skills").rglob("SKILL.md")}
    ids = await bridge.generate_pending(repo, run.run_id)
    assert len(ids) == len(calls) == 1
    draft = repo.skill_experience(ids[0])
    assert draft.source == "sdk" and draft.status == "proposed" and draft.skill_id == "lr-payment"
    assert json.loads(draft.context)["task_id"] == "payment"
    assert (bridge.control.tokens_in, bridge.control.tokens_out) == (35, 15)
    assert await bridge.generate_pending(repo, run.run_id) == []
    assert len(calls) == 1 and repo.approved_skill_experiences() == []
    assert bridge.rail.auto_save is False and bridge.rail.experience_sharer is None
    with pytest.raises(ValueError):
        await bridge.rail.approve_record("fake")
    assert not list((tmp_path / "sdk").rglob("evolutions.json"))
    assert all(path.read_bytes() == value for path, value in baseline.items())
    assert experience_prompt("payment_reviewer", repo.skill_experience_snapshot(run.run_id)) == ""

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "review",
            "approve",
            "--home",
            str(home),
            "--id",
            draft.id,
            "--reviewer",
            "离线测试审核员",
            "--reason",
            "仅批准调查方法",
            "--expected-version",
            "1",
        ],
    )
    assert review_cli() == 0
    other_case = open_agent_case(repo, REPO / "data/dev/dev-002")
    other_run = begin_agent_run(repo, other_case)
    snapshot = repo.skill_experience_snapshot(other_run.run_id)
    assert PATCH["content"] in experience_prompt("payment_reviewer", snapshot)
    assert experience_prompt("contract_reviewer", snapshot) == ""
    repo.review_skill_experience(draft.id, "retire", "离线测试审核员", "停用后续经验", 2)
    assert PATCH["content"] in experience_prompt("payment_reviewer", snapshot)
    assert repo.approved_skill_experiences() == []


@pytest.mark.parametrize("gate", ["disabled", "incomplete", "usage", "findings", "wrong_member"])
async def test_no_generation_without_trusted_completed_covered_run(agent_repo, tmp_path, monkeypatch, gate):
    """SKL-R4.1: no source attribution, completion, usage or findings means no generation."""
    repo, run, _ = agent_repo
    calls = mock_model(monkeypatch)
    bridge = reviewed_bridge(tmp_path / "sdk", enabled=gate != "disabled")
    if gate == "incomplete":
        bridge.completed.remove("docs")
    elif gate == "usage":
        bridge.control.tokens_in = bridge.control.tokens_out = 0
    elif gate == "findings":
        bridge.pending = {"contract": "该角色没有对应持久化结论"}
    elif gate == "wrong_member":
        bridge.pending.clear()
        bridge.observe(
            TeamEvent.TASK_REVISION_REQUESTED, {"task_id": "payment", "member_name": "doc_clerk", "feedback": "伪造"}
        )
    bridge.observe("chat.ask_user_question", {"task_id": "payment", "feedback": "伪造模型输出"})
    assert await bridge.generate_pending(repo, run.run_id) == []
    assert not calls and not repo.skill_experiences()


@pytest.mark.parametrize("patch", [{**PATCH, "action": "replace"}, {**PATCH, "target": "script"}])
async def test_unsafe_sdk_changes_cannot_be_saved(agent_repo, tmp_path, monkeypatch, patch):
    """SKL-R4.1: replacement/script suggestions never enter the human approval repository."""
    repo, run, _ = agent_repo
    mock_model(monkeypatch, patch)
    bridge = reviewed_bridge(tmp_path / "sdk")
    assert await bridge.generate_pending(repo, run.run_id) == []
    assert not repo.skill_experiences()


async def test_missing_sdk_usage_fails_closed_and_never_retries(agent_repo, tmp_path, monkeypatch):
    """ORC-R5.2: optimizer calls use the same verified budget as all team members."""
    repo, run, _ = agent_repo
    calls = mock_model(monkeypatch, usage=False)
    bridge = reviewed_bridge(tmp_path / "sdk")
    await bridge.generate_pending(repo, run.run_id)
    assert bridge.control.failed.is_set() and not repo.skill_experiences()
    await bridge.generate_pending(repo, run.run_id)
    assert len(calls) == 1


def clerk_submission(repo, run):
    """Create actual grounding acceptance/rejection from a dev source line, never from truth."""
    docs = DocFieldService(repo)
    hit = docs.search(run.case_id, "批复编号")["hits"][0]
    short = hit["ref"].split(":", 1)[0]
    line = docs.cited_lines(run.case_id, short, [hit["ref"]])[0]
    value = line.text.partition("：")[2].strip()
    assert value
    docs.classify(run.case_id, short, "credit_approval", "na", [hit["ref"]])
    rejected = docs.submit(
        run.case_id, short, [{"key": "approval_no", "value": "合成的不存在编号", "refs": [hit["ref"]]}]
    )
    accepted = docs.submit(run.case_id, short, [{"key": "approval_no", "value": value, "refs": [hit["ref"]]}])
    assert rejected["rejected"] and accepted["accepted"] == ["approval_no"]
    return hit["ref"]


async def test_clerk_method_draft_uses_current_run_grounding_ledger(agent_repo, tmp_path, monkeypatch):
    repo, run, _ = agent_repo
    ref = clerk_submission(repo, run)
    calls = mock_model(monkeypatch, {**PATCH, "content": "录入批复编号时先引用完整原文行，拒收后核对原文再提交。"})
    bridge = reviewed_bridge(tmp_path / "sdk", task_id="docs")
    evidence = bridge._evidence(repo, run.run_id, "doc_clerk")
    assert [item["accepted"] for item in evidence] == [False, True]
    assert all(item["refs"] == [ref] and item["run_id"] == run.run_id for item in evidence)
    assert all("value" not in item and "input_json" not in item for item in evidence)
    ids = await bridge.generate_pending(repo, run.run_id)
    assert len(ids) == len(calls) == 1
    draft = repo.skill_experience(ids[0])
    assert draft.skill_id == "lr-doc-clerk" and draft.status == "proposed" and draft.source == "sdk"


async def test_clerk_cannot_use_earlier_run_submissions_for_new_feedback(agent_repo, tmp_path, monkeypatch):
    repo, run, _ = agent_repo
    clerk_submission(repo, run)
    with transaction(repo.engine) as session:
        old = session.get(RunRow, run.run_id)
        old.status = "completed"
        session.add(old)
    fresh = begin_agent_run(repo, run.case_id)
    calls = mock_model(monkeypatch)
    bridge = reviewed_bridge(tmp_path / "sdk", task_id="docs")
    assert bridge._evidence(repo, fresh.run_id, "doc_clerk") == []
    assert await bridge.generate_pending(repo, fresh.run_id) == []
    assert not calls and not repo.skill_experiences()
