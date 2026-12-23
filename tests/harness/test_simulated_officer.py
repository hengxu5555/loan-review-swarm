"""Synthetic evaluator must never approve a call it did not explicitly answer."""

import copy

import pytest

from loanreview.harness.officer import Interaction
from loanreview.harness.simulated_officer import SimulatedOfficer


def fixture():
    state = {"case_id": "synthetic", "status": "awaiting_human", "findings": [
        {"finding_id": "abcd1234", "check_id": "C-USE-002", "subject_key": "invoice",
         "status": "needs_human", "message": "合成近义品名"}], "pending": [], "policies": [], "decisions": []}
    truth = {"synthetic": True, "officer_answers": [{"check_id": "C-USE-002", "action": "OVERRIDE_PASS",
        "comment": "标注审核员：本合成品名对应原材料", "promote_to_policy": True}]}
    args = {"case_id": "synthetic", "actor": "chief_reviewer", "finding_id": "Fabcd1234",
            **{key: truth["officer_answers"][0][key] for key in ("action", "comment", "promote_to_policy")}}
    return state, truth, args


async def test_response_and_exact_approval_are_deterministic_and_replay_is_rejected():
    state, truth, args = fixture()
    officer = SimulatedOfficer(truth, lambda: state)
    assert not (await officer.confirm(Interaction("before", "a", "mcp_lr_decision_record", args))).approved
    text = await officer.reply({})
    assert text == await SimulatedOfficer(truth, lambda: state).reply({})
    assert "沉淀为口径" in text and await officer.reply({}) is None
    assert not (await officer.confirm(Interaction("changed", "b", "mcp_lr_decision_record",
                                                 {**args, "comment": "模型自行编造"}))).approved
    request = Interaction("exact", "c", "mcp_lr_decision_record", args)
    assert (await officer.confirm(request)).approved
    assert not (await officer.confirm(request)).approved


async def test_ambiguous_subject_and_changed_evidence_are_not_approved():
    state, truth, args = fixture()
    officer = SimulatedOfficer(truth, lambda: state)
    await officer.reply({})
    state["findings"][0]["message"] = "更正的原文"
    assert not (await officer.confirm(Interaction("changed", "a", "mcp_lr_decision_record", args))).approved
    state["findings"].append({**state["findings"][0], "finding_id": "abcd5678", "subject_key": "other"})
    other = SimulatedOfficer(truth, lambda: state)
    assert "没有对应裁决" in await other.reply({})
    assert len(other.unmatched) == 2


async def test_finalization_needs_prior_reply_and_same_report():
    state = {"case_id": "synthetic", "status": "drafted", "findings": [], "pending": [], "report": {"a": 1}}
    officer = SimulatedOfficer({"synthetic": True}, lambda: state)
    args = {"case_id": "synthetic", "actor": "chief_reviewer"}
    assert not (await officer.confirm(Interaction("no", "a", "mcp_lr_report_finalize", args))).approved
    await officer.reply({})
    previous = copy.deepcopy(state)
    state["report"]["a"] = 2
    assert not (await officer.confirm(Interaction("stale", "b", "mcp_lr_report_finalize", args))).approved
    state.update(previous)
    assert (await officer.confirm(Interaction("yes", "c", "mcp_lr_report_finalize", args))).approved


def test_non_synthetic_truth_rejected():
    with pytest.raises(ValueError):
        SimulatedOfficer({}, lambda: {})


async def test_independent_expected_result_does_not_fail_every_subject():
    state, _, _ = fixture()
    state["findings"].append({**state["findings"][0], "finding_id": "efab1234", "subject_key": "other"})
    truth = {"synthetic": True, "expected_findings": [{"check_id": "C-USE-002", "status": "fail"}]}
    officer = SimulatedOfficer(truth, lambda: state)
    assert "没有对应裁决" in await officer.reply({})
    assert not officer.replied
    state["findings"][1]["status"] = "pass"
    unique = SimulatedOfficer(truth, lambda: state)
    assert "OVERRIDE_FAIL" in await unique.reply({})
    assert set(unique.replied) == {"abcd1234"}


async def test_flow_adjudication_is_typed_and_still_requires_each_exact_confirmation():
    state, truth, args = fixture()
    officer = SimulatedOfficer(truth, lambda: state)
    result = await officer.adjudicate({"decisions": "untrusted runtime input"})
    assert result == {"decisions": [{"finding": "Fabcd1234", **{
        key: args[key] for key in ("action", "comment", "promote_to_policy")}}]}
    assert (await officer.confirm(Interaction("flow-1", "flow-call", "mcp_lr_decision_record", args))).approved
    assert not (await officer.confirm(Interaction("flow-2", "changed-call", "mcp_lr_decision_record",
                                                 {**args, "comment": "模型伪造"}))).approved
