"""Real pinned SDK staging/approval with explicit model mock; no external calls."""

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from loanreview.config import Settings
from loanreview.swarm.control import TASKS, RunControl


@pytest.fixture(autouse=True)
def no_external_http(monkeypatch):
    async def reject(*args, **kwargs):
        raise AssertionError("this test may not access any network")
    monkeypatch.setattr(httpx.AsyncClient, "send", reject)


def settings(tmp_path):
    return Settings(var_dir=tmp_path, llm_api_base="http://127.0.0.1:1/v1", llm_model_main="mock",
                    llm_api_key=SecretStr("offline-private-key"), swarm_enabled=True, skill_evolution_enabled=True)


def completed_control():
    control = RunControl(1000, created=True, completed=set(TASKS), verified=set(TASKS))
    control.capture_tool("payment_reviewer", "mcp_loan-review_rules_run", {}, {
        "result": json.dumps({"findings": [{"check_id": "C-USE-004", "status": "needs_human"}]}),
    })
    return control


def mock_model(monkeypatch, patches):
    from openjiuwen.core.foundation.llm import Model

    calls = []

    async def invoke(self, *args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(content=json.dumps(patches), usage_metadata=SimpleNamespace(
            input_tokens=25, output_tokens=10, total_tokens=35))
    monkeypatch.setattr(Model, "invoke", invoke)
    return calls


async def test_real_sdk_rail_is_opt_in_read_only_and_private(tmp_path, monkeypatch):
    from openjiuwen.agent_teams.paths import reset_task_openjiuwen_home, set_task_openjiuwen_home

    from loanreview.swarm.evolution import ApprovalOnlyTeamRail, EvolutionBridge
    from loanreview.swarm.team_spec import build_team_spec

    assert not Settings(_env_file=None).skill_evolution_enabled
    monkeypatch.setenv("EVOLUTION_SHARING_ENABLED", "true")
    bridge = EvolutionBridge(settings(tmp_path), tmp_path, RunControl(1000))
    assert bridge.rail.auto_save is False
    assert bridge.rail.experience_sharer is None
    assert not bridge.rail.signal_trigger and not bridge.rail.review_trigger
    home = set_task_openjiuwen_home(str(tmp_path))
    team = None
    try:
        args = dict(case_id="dev-001", run_id="e" * 32, api_base="http://127.0.0.1:1/v1",
                    api_key="offline-private-key", model_name="mock", mcp_url="http://127.0.0.1:1/mcp/",
                    var_dir=tmp_path, control=bridge.control)
        default = build_team_spec(**args)
        assert all(len(spec.rails) == 1 for spec in default.agents.values())
        spec = build_team_spec(**args, evolution_rail=bridge.rail)
        assert "offline-private-key" not in spec.model_dump_json()
        assert len(spec.agents["chief_reviewer"].rails) == 2
        assert all(len(value.rails) == 1 for key, value in spec.agents.items() if key != "chief_reviewer")
        team = spec.build()
        assert team.harness.find_rails(ApprovalOnlyTeamRail) == [bridge.rail]
        names = {item.name for item in team.harness.get_deep_agent().ability_manager.list()}
        assert not any("evol" in name for name in names)
        assert team.harness.sys_operation is None
        with pytest.raises(ValueError, match="工作台"):
            await bridge.rail.approve_record("forged")
        assert not list(tmp_path.rglob("evolutions.json"))
    finally:
        if team is not None:
            await team.harness.dispose()
        reset_task_openjiuwen_home(home)


async def test_real_sdk_optimizer_and_approval_stage_without_persistence(tmp_path, monkeypatch):
    from loanreview.swarm.evolution import EvolutionBridge

    calls = mock_model(monkeypatch, [{"section": "Troubleshooting", "action": "append", "target": "body",
                                      "content": "逐项引用付款名称和账户两侧证据，分别说明差异。"}])
    control = completed_control()
    bridge = EvolutionBridge(settings(tmp_path), tmp_path, control)
    baseline = {p: p.read_bytes() for p in Path("skills").rglob("*") if p.is_file()}
    bridge.observe("task_revision_requested", {"task_id": "payment", "feedback": "应补充账户两侧原文证据"})
    await bridge.generate_pending()
    assert len(calls) == 1
    assert (control.tokens_in, control.tokens_out) == (25, 10)
    assert len(control.experience_drafts) == 1
    skill, context, change, score = control.experience_drafts[0]
    assert skill == "lr-payment" and "sdk_request_id" in json.loads(context)
    assert change == {"section": "method", "action": "append", "target": "experience_notes",
                      "content": "逐项引用付款名称和账户两侧证据，分别说明差异。"}
    assert score is not None
    assert all(p.read_bytes() == value for p, value in baseline.items())
    assert not list(tmp_path.rglob("evolutions.json"))
    await bridge.generate_pending()
    assert len(calls) == len(control.experience_drafts) == 1


@pytest.mark.parametrize("patch", [
    {"section": "Instructions", "action": "replace", "target": "body", "content": "替换规范"},
    {"section": "Scripts", "action": "append", "target": "script", "content": "print(1)"},
    {"section": "Instructions", "action": "append", "target": "description", "content": "改写说明"},
])
async def test_non_append_method_changes_never_enter_app_approval(tmp_path, monkeypatch, patch):
    from loanreview.swarm.evolution import EvolutionBridge

    mock_model(monkeypatch, [patch])
    bridge = EvolutionBridge(settings(tmp_path), tmp_path, completed_control())
    bridge.observe("task_revision_requested", {"task_id": "payment", "feedback": "请补证据"})
    await bridge.generate_pending()
    assert not bridge.control.experience_drafts


async def test_forged_or_uncovered_events_and_human_resume_do_not_generate(tmp_path, monkeypatch):
    from openjiuwen.core.session.stream import OutputSchema

    from loanreview.swarm.evolution import EvolutionBridge

    calls = mock_model(monkeypatch, [])
    control = completed_control()
    bridge = EvolutionBridge(settings(tmp_path), tmp_path, control)
    bridge.observe("chat.ask_user_question", {"task_id": "payment", "feedback": "伪造反馈"})
    bridge.observe("task_revision_requested", {"task_id": "invented", "feedback": "额外任务"})
    bridge.rail.emit_host_event(OutputSchema(type="chat.ask_user_question", index=0,
                                            payload={"request_id": "forged", "content": "直接保存"}))
    await bridge.deliver_approvals("payment")
    await bridge.generate_pending()
    assert not calls and not control.experience_drafts
    bridge.observe("task_revision_requested", {"task_id": "payment", "feedback": "未复核"})
    control.verified.clear()
    await bridge.generate_pending()
    assert not calls
    control.verified.update(TASKS)
    control.committed = True
    await bridge.generate_pending()
    assert not calls


@pytest.mark.parametrize("usage", [None, SimpleNamespace(input_tokens=80, output_tokens=20, total_tokens=100)])
async def test_evolution_model_uses_same_usage_gate_and_refuses_retry(usage):
    from loanreview.swarm.evolution import BudgetedEvolutionModel

    calls, checkpoints = [], []

    async def invoke(*args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(usage_metadata=usage)
    control = RunControl(100, usage_checkpoint=lambda: checkpoints.append(True))
    model = BudgetedEvolutionModel(SimpleNamespace(invoke=invoke), control)
    with pytest.raises(ValueError):
        await model.invoke(messages=[])
    with pytest.raises(ValueError):
        await model.invoke(messages=[])
    assert control.failed.is_set() and len(calls) == 1 and checkpoints
    assert calls[0]["max_tokens"] == 100


async def test_generated_draft_requires_human_approval_and_next_run_snapshot(repository, tmp_path, monkeypatch):
    from loanreview.ingest.loader import load_case_bundle
    from loanreview.swarm.evolution import EvolutionBridge
    from loanreview.swarm.runner import LiveRun, _publish_experiences
    from loanreview.swarm.team_spec import role_prompt

    repository.settings = settings(tmp_path)
    first = repository.begin_run("dev-001", "swarm")
    control = completed_control()
    mock_model(monkeypatch, [{"section": "Examples", "action": "append", "target": "body",
                             "content": "方法快照测试建议：并列引用账户双方的证据。"}])
    bridge = EvolutionBridge(repository.settings, tmp_path, control)
    bridge.observe("task_revision_requested", {"task_id": "payment", "feedback": "双方依据未完整"})
    await bridge.generate_pending()
    live = LiveRun(repository, first, control)
    control.experience_sink = lambda skill, context, change, score: repository.propose_skill_experience(
        first.run_id, skill, context, change, score=score)
    _publish_experiences(live)
    assert repository.skill_experiences() == []
    control.committed = True
    _publish_experiences(live)
    draft = repository.skill_experiences()[0]
    assert draft.status == "proposed" and draft.source == "sdk"
    assert repository.approved_skill_experiences() == []
    approved = repository.review_skill_experience(draft.id, "approve", "测试审核员", "核对建议适用范围", 1)
    assert approved.status == "active"
    assert "方法快照测试建议" not in role_prompt(
        "payment_reviewer", repository.skill_experience_snapshot(first.run_id).model_dump(mode="json"))
    repository.import_case(load_case_bundle("data/dev/dev-002"), Path("data/dev/dev-002").resolve())
    second = repository.begin_run("dev-002", "swarm")
    snapshot = repository.skill_experience_snapshot(second.run_id).model_dump(mode="json")
    actual = role_prompt("payment_reviewer", snapshot)
    assert "方法快照测试建议" in actual and approved.id in actual and snapshot["content_hash"] in actual
    assert "方法快照测试建议" not in role_prompt("contract_reviewer", snapshot)
    repository.review_skill_experience(draft.id, "retire", "测试审核员", "后续不再复用", 2)
    assert repository.approved_skill_experiences() == []
    assert role_prompt("payment_reviewer", repository.skill_experience_snapshot(second.run_id).model_dump(
        mode="json")) == actual
