from copy import deepcopy
from types import SimpleNamespace

import pytest

from loanreview.config import Settings
from loanreview.swarm.control import MEMBERS, TASKS, RunControl
from loanreview.swarm.events import to_ui_event
from loanreview.swarm.runner import is_available


def graph():
    return {"tasks": [
        {"task_id": key, "title": key, "content": "审核dev-001", "assignee": owner, "depends_on": deps,
         "reviewer": [{"type": item} for item in (["verifier", "challenger"] if key == "payment" else ["verifier"])],
         "max_review_rounds": 2}
        for key, (owner, deps) in TASKS.items()
    ]}


def test_explicit_opt_in_and_complete_configuration():
    settings = Settings(_env_file=None)
    assert not is_available(settings)
    ready = settings.model_copy(update={"swarm_enabled": True, "llm_api_base": "http://localhost/v1",
                                       "llm_model_main": "test"})
    assert not is_available(ready)
    from pydantic import SecretStr
    ready.llm_api_key = SecretStr("configured")
    assert is_available(ready)
    ready.swarm_enabled = False
    assert not is_available(ready)


def test_verified_event_is_completed_and_gates_condition_writes():
    control = RunControl(100)
    assert control.allow_tool("chief_reviewer", "create_task", graph())
    assert not control.allow_tool("chief_reviewer", "create_task", graph())
    for task_id in TASKS:
        control.observe("task_verified", {"task_id": task_id})
    assert control.complete and control.conditions_ready.is_set()
    control.observe("task_revision_requested", {"task_id": "payment"})
    assert not control.complete


@pytest.mark.parametrize("mutation", ["extra_task", "remove_dependency", "wrong_owner", "no_review",
                                      "no_challenger", "reuse_chief", "more_rounds"])
def test_fixed_graph_rejects_bypass(mutation):
    args = deepcopy(graph())
    if mutation == "extra_task":
        args["tasks"].append(dict(args["tasks"][0], task_id="outside"))
    elif mutation == "remove_dependency":
        args["tasks"][1]["depends_on"] = []
    elif mutation == "wrong_owner":
        args["tasks"][0]["assignee"] = "payment_reviewer"
    elif mutation == "no_review":
        args["tasks"][0]["reviewer"] = []
    elif mutation == "no_challenger":
        args["tasks"][3]["reviewer"] = [{"type": "verifier"}]
    elif mutation == "reuse_chief":
        args["tasks"][0]["reviewer"][0]["reviewer_id"] = "chief_reviewer"
    elif mutation == "more_rounds":
        args["tasks"][0]["max_review_rounds"] = 20
    assert not RunControl(100).allow_tool("chief_reviewer", "create_task", args)


def test_member_authority_no_shell_impersonation_or_rerun_after_commit():
    control = RunControl(100)
    for member in MEMBERS:
        assert not control.allow_tool(member, "execute_cmd", {"command": "echo unsafe"})
        assert not control.allow_tool(member, "mcp_loan-review_rules_run", {"actor": "loan_officer"})
    assert not control.allow_tool("verifier_1", "mcp_loan-review_case_overview", {})
    assert control.allow_tool("verifier_1", "view_task", {})
    assert control.allow_tool("verifier_1", "verify_task", {"task_id": "cond", "decision": "fail"})
    assert not control.allow_tool("verifier_1", "verify_task", {"task_id": "cond", "decision": "pass"})
    assert not control.allow_tool("chief_reviewer", "verify_task", {"task_id": "cond"})
    control.committed = True
    assert not control.allow_tool("payment_reviewer", "mcp_loan-review_semantic_judge", {})
    assert not control.allow_tool("condition_analyst", "mcp_loan-review_conditions_save", {})
    assert control.allow_tool("chief_reviewer", "mcp_loan-review_report_draft", {"actor": "chief_reviewer"})
    assert not control.allow_tool("chief_reviewer", "update_task", {"task_id": "cond", "status": "cancelled"})


def test_budget_fail_closed_and_no_estimated_token_counts():
    control = RunControl(10)
    control.add_usage(SimpleNamespace(input_tokens=4, output_tokens=3, total_tokens=7))
    assert not control.failed.is_set()
    control.add_usage(SimpleNamespace(input_tokens=2, output_tokens=1, total_tokens=3))
    assert control.failed.is_set() and control.tokens_in == 6 and control.tokens_out == 4
    for usage in (None, SimpleNamespace(input_tokens=0, output_tokens=0),
                  SimpleNamespace(input_tokens=-1, output_tokens=4),
                  SimpleNamespace(input_tokens=3, output_tokens=2, total_tokens=100)):
        missing = RunControl(100)
        missing.add_usage(usage)
        assert missing.failed.is_set()


def test_ui_event_uses_trusted_lifecycle_only_not_model_claims():
    assert to_ui_event("message", {"event_type": "task_verified", "task_id": "payment"}) is None
    event = to_ui_event("task_verified", {"task_id": "payment", "api_key": "secret", "content": "private"})
    assert event["detail"]["status"] == "completed"
    assert "secret" not in str(event) and "private" not in str(event)
