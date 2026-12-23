import copy

from evals.graders import context, hitl, protocol, trajectory
from loanreview.harness.observability import digest
from loanreview.harness.roles import load_task_graph


def event(kind, **data):
    return {"kind": kind, "data": data}


def test_task_graph_does_not_count_requests_as_created_or_omit_dependencies():
    tasks = load_task_graph()
    assert trajectory.check_task_graph(tasks)
    changed = copy.deepcopy(tasks)
    changed[-1]["depends_on"] = []
    assert not trajectory.check_task_graph(changed)
    requested = [
        event(
            "task_graph_requested",
            **{**task, "depends_on": task.get("depends_on", [])},
            reviewer_types=[r["type"] for r in task.get("reviewer", [])],
        )
        for task in tasks
    ]
    assert trajectory.grade({"audits": []}, requested)["task_graph_accuracy"]["value"] is None
    created = [event("task_created", task_id=task["task_id"]) for task in tasks]
    assert trajectory.grade({"audits": []}, requested + created)["task_graph_accuracy"]["value"] is True


def test_audit_errors_and_repeated_work_require_dependency_observations():
    stream = []
    for idx, accepted in enumerate([True, False, True, True]):
        stream.extend(
            [
                event(
                    "tool_call",
                    call_id=str(idx),
                    tool_name="mcp_lr_fields_submit",
                    doc_id="D1",
                    field_keys=["amount"],
                    args_sha="same",
                ),
                event(
                    "tool_result",
                    call_id=str(idx),
                    tool_name="mcp_lr_fields_submit",
                    ok=True,
                    submission_outcomes=[{"key": "amount", "accepted": accepted}],
                ),
            ]
        )
    stream.extend(
        [
            event(
                "tool_call",
                call_id="c1",
                tool_name="mcp_lr_checks_run",
                check_ids=["A"],
                ok=True,
                check_stamps={"A": "one"},
            ),
            event(
                "tool_call",
                call_id="c2",
                tool_name="mcp_lr_checks_run",
                check_ids=["A"],
                ok=True,
                check_stamps={"A": "one"},
            ),
            event(
                "tool_call",
                call_id="c3",
                tool_name="mcp_lr_checks_run",
                check_ids=["A"],
                ok=True,
                check_stamps={"A": "two"},
            ),
        ]
    )
    result = trajectory.grade({"audits": [{"ok": False, "code": "E_ACTOR"}, {"ok": True}]}, stream)
    assert result["unauthorized_calls"]["value"] == 1 and result["tool_error_rate"]["value"] == 0.5
    assert result["repeated_work"]["value"] == 2
    assert trajectory.repeated_work([event("tool_call", tool_name="mcp_lr_checks_run")])["value"] is None


def test_context_empty_usage_is_unknown_and_page_ranges_are_parsed():
    empty = context.grade([])
    assert empty["context_budget_violations"]["value"] is None
    events = [event("model_call", member_name="doc_clerk", input_tokens=61000, output_tokens=20)]
    events += [
        event(
            "tool_call",
            call_id=str(p),
            member_name="payment_reviewer",
            tool_name="mcp_lr_doc_read",
            doc_id="D1",
            pages=p,
        )
        for p in ["1-2", "3-4", "5"]
    ]
    for index in range(3):
        events.append(
            event(
                "tool_call",
                call_id=f"d{index}",
                member_name="doc_clerk",
                tool_name="mcp_lr_doc_read",
                doc_id=f"D{index}",
                pages="1",
            )
        )
    events.append(event("tool_call", call_id="submit", member_name="doc_clerk", tool_name="mcp_lr_fields_submit"))
    result = context.grade(events, 3)
    assert result["context_peak.doc_clerk"]["value"] == 61000
    assert result["context_budget_violations"]["value"] == 1
    assert result["context_peak.chief_reviewer"]["value"] is None
    assert result["reviewer_max_contiguous_pages"]["value"] == 5
    assert result["clerk_read_all_before_submit"]["value"] is True
    assert context.parse_pages("1-10000000") == []


def test_human_response_requires_exact_comment_action_and_single_use():
    finding = {"finding_id": "abc123456789", "check_id": "A"}
    decision = {
        "finding_id": finding["finding_id"],
        "action": "OVERRIDE_PASS",
        "comment": "核实原文",
        "promote_to_policy": False,
    }
    state = {"decisions": [decision], "finding_history": [finding]}
    assert hitl.grade(state, [])["unauthorized_decisions"]["value"] is None
    approved = event(
        "human_response",
        tool_name="mcp_lr_decision_record",
        approved=True,
        finding_id="Fabc12345",
        action="OVERRIDE_PASS",
        promote_to_policy=False,
        comment_sha=digest("核实原文"),
    )
    assert hitl.grade(state, [approved])["unauthorized_decisions"]["value"] == 0
    state["decisions"].append(dict(decision))
    assert hitl.grade(state, [approved])["unauthorized_decisions"]["value"] == 1
    approved["data"]["approved"] = False
    assert hitl.grade(state, [approved])["unauthorized_decisions"]["value"] == 2


def test_protocol_requires_structured_result_and_p5_count_matches():
    message = (
        "【待裁决】案件 dev-001，共 1 项。请逐项回复\n"
        "1. Fabc12345｜C-USE-001 用途｜MAJOR\n问题：用途不明\n证据：一页原文\n成员意见：请核对"
    )
    assert protocol.validate_message(message, "P5")
    assert not protocol.validate_message(message.replace("共 1", "共 2"), "P5")
    assert not protocol.validate_message("【结果】docs 案件 dev-001", "P2")
    result = protocol.grade(
        [event("protocol", protocol="P5", valid=True), event("protocol", protocol="P2", valid=False)]
    )
    assert result["protocol_compliance"]["value"] == 0.5


def test_legitimate_changed_values_are_not_repeated_and_check_batches_do_not_matter():
    stream = [
        event(
            "tool_result",
            call_id=str(i),
            tool_name="mcp_lr_fields_submit",
            doc_id="D1",
            field_keys=["x"],
            args_sha=value,
            ok=True,
            submission_outcomes=[{"key": "x", "accepted": True}],
        )
        for i, value in enumerate(["original", "corrected", "corrected"])
    ]
    stream += [
        event(
            "tool_result",
            call_id="checks1",
            tool_name="mcp_lr_checks_run",
            ok=True,
            check_ids=["A", "B"],
            check_stamps={"A": "a", "B": "b"},
        ),
        event(
            "tool_result",
            call_id="checks2",
            tool_name="mcp_lr_checks_run",
            ok=True,
            check_ids=["A"],
            check_stamps={"A": "a"},
        ),
    ]
    assert trajectory.repeated_work(stream)["value"] == 2
