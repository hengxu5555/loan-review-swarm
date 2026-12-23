"""Real SDK metadata/context APIs; no external model or invented measurements."""

import json
from types import SimpleNamespace

from openjiuwen.core.single_agent.rail.base import ModelCallInputs, ToolCallInputs

from loanreview.harness.guard import RoleGuard
from loanreview.harness.observability import protocol_metadata, result_metadata, tool_metadata
from loanreview.harness.roles import load_all, load_task_graph
from loanreview.harness.trajectory import Trajectory
from loanreview.swarm.control import RunControl


async def test_rejected_arguments_are_also_safe_to_resend_as_history():
    from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall

    guard = RoleGuard("doc_clerk", load_all(), RunControl(100), load_task_graph())
    valid = '{"case_id":"A","actor":"doc_clerk"}'
    calls = [ToolCall(id=str(i), type="function", name="mcp_lr_doc_classify", arguments=raw)
             for i, raw in enumerate(('{bad', valid))]
    response = SimpleNamespace(tool_calls=calls, content="", usage_metadata=SimpleNamespace(
        input_tokens=3, output_tokens=5, total_tokens=8))
    await guard.after_model_call(SimpleNamespace(inputs=ModelCallInputs(response=response)))
    assert json.loads(calls[0].arguments) == {"__lr_rejected__": "E_TOOL_JSON"}
    assert calls[1].arguments == valid
    inputs = ToolCallInputs(tool_name=calls[0].name, tool_args=calls[0].arguments, tool_call=calls[0])
    ctx = SimpleNamespace(inputs=inputs, extra={}, request_force_finish=lambda _: None)
    await guard.before_tool_call(ctx)
    assert ctx.extra["_skip_tool_calls"] == {"0": True}
    assert not guard.control.failed.is_set() and guard.control.tokens_in == 3


async def test_unparseable_authorized_tool_is_skipped_per_call_and_never_sent(tmp_path):
    path = tmp_path / "trajectory.jsonl"
    guard = RoleGuard("doc_clerk", load_all(), RunControl(100), load_task_graph(), Trajectory(path, []))
    stopped = []
    inputs = ToolCallInputs(tool_name="mcp_lr_doc_classify", tool_args='{"private": "private-raw",}',
                            tool_call=SimpleNamespace(id="call-bad"))
    ctx = SimpleNamespace(inputs=inputs, extra={}, request_force_finish=stopped.append)
    await guard.before_tool_call(ctx)
    assert ctx.extra["_skip_tool_calls"] == {"call-bad": True}
    assert not stopped and not guard.control.failed.is_set()
    assert inputs.tool_result["ok"] is False and inputs.tool_msg.tool_call_id == "call-bad"
    assert "E_TOOL_JSON" in path.read_text() and "private-raw" not in path.read_text()
    assert "private-raw" not in inputs.tool_msg.content
    for name, raw in [("doc_classify", '{"actor":"other"}'), ("report_finalize", "{")]:
        inputs = ToolCallInputs(tool_name="mcp_lr_" + name, tool_args=raw, tool_call=SimpleNamespace(id="other"))
        guard = RoleGuard("doc_clerk", load_all(), RunControl(100), load_task_graph())
        await guard.before_tool_call(SimpleNamespace(inputs=inputs, extra={}, request_force_finish=stopped.append))
        assert guard.control.failed.is_set()
    assert len(stopped) == 2


async def test_peer_delivery_requires_one_known_recipient_and_captures_p2_note(tmp_path):
    for target, allowed in [
        ({"to": "doc_clerk"}, True), ({"to": "leader"}, True), ({"to": "user"}, True),
        ({"to": "*"}, False), ({"to": ["doc_clerk"]}, False), ({"to": "external"}, False),
        ({"to": "doc_clerk", "targets": ["chief_reviewer"]}, False), ({"targets": ["user"]}, False),
    ]:
        guard = RoleGuard("payment_reviewer", load_all(), RunControl(100), load_task_graph())
        stopped = []
        args = {**target, "content": "仅传单据短号"}
        await guard.before_tool_call(SimpleNamespace(
            inputs=ToolCallInputs(tool_name="send_message", tool_args=args), request_force_finish=stopped.append,
        ))
        assert bool(stopped) is not allowed
    path = tmp_path / "p2.jsonl"
    guard = RoleGuard("doc_clerk", load_all(), RunControl(100), load_task_graph(), Trajectory(path, []))
    args = {"task_id": "docs", "summary": "已录入", "note": "【结果】docs 案件 C-SYNTHETIC\n单据：1 份"}
    inputs = ToolCallInputs(tool_name="member_complete_task", tool_args=args)
    await guard.before_tool_call(SimpleNamespace(inputs=inputs))
    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert any(r["kind"] == "protocol" and "P2" in r["data"].values() for r in records)
    assert "C-SYNTHETIC" not in path.read_text()


async def test_role_guard_advertises_only_executable_capabilities():
    all_tools = [
        "mcp_lr_case_overview", "mcp_lr_doc_read", "mcp_lr_report_finalize", "mcp_other_shell",
        "create_task", "view_task", "send_message", "member_complete_task", "verify_task",
        "bash", "read_file", "clean_team", "skill_tool", "future_sdk_tool",
    ]
    cases = [
        ("chief_reviewer", False, {0, 2, 4, 5, 6}),
        ("doc_clerk", False, {0, 1, 5, 6, 7}),
        ("doc_clerk", True, {0, 1}),
        ("verifier_temp", False, {5, 8}),
    ]
    for role, single, expected in cases:
        guard = RoleGuard(role, load_all(), RunControl(100), load_task_graph(), single_mode=single)
        tools = [
            ({"function": {"name": name}} if i % 2 else SimpleNamespace(name=name))
            for i, name in enumerate(all_tools)
        ]
        ctx = SimpleNamespace(inputs=ModelCallInputs(tools=list(tools)))
        await guard.before_model_call(ctx)
        assert ctx.inputs.tools == [tools[i] for i in sorted(expected)]


async def test_structural_tool_and_usage_trace_retains_metrics_but_not_content(tmp_path):
    path = tmp_path / "trajectory.jsonl"
    writer = Trajectory(path, ["a-private-key"])
    guard = RoleGuard("doc_clerk", load_all(), RunControl(100), load_task_graph(), writer)
    raw = {"case_id": "A", "doc": "D01", "actor": "doc_clerk",
           "fields": [{"key": "borrower_name", "value": "不应留在轨迹的正文", "refs": ["D01:L1.2"]}]}
    context = SimpleNamespace(inputs=ToolCallInputs(tool_name="mcp_lr_fields_submit", tool_args=raw,
        tool_call=SimpleNamespace(id="call-1")), request_force_finish=lambda _: None)
    await guard.before_tool_call(context)
    context.inputs.tool_result = {"result": json.dumps({"ok": True, "data": {
        "accepted": ["borrower_name"], "rejected": []}})}
    await guard.after_tool_call(context)
    await guard.after_model_call(SimpleNamespace(inputs=ModelCallInputs(response=SimpleNamespace(
        usage_metadata=SimpleNamespace(input_tokens=10, output_tokens=5, total_tokens=15), content="a-private-key"))))
    values = [json.loads(line) for line in path.read_text().splitlines()]
    assert values[-1]["data"]["input_tokens"] == 10
    assert values[0]["data"]["field_keys"] == ["borrower_name"]
    assert values[1]["data"]["submission_outcomes"][0]["accepted"] is True
    assert values[0]["data"]["args_sha"] == tool_metadata("mcp_lr_fields_submit", raw)["args_sha"]
    assert "不应留在轨迹" not in path.read_text() and "a-private-key" not in path.read_text()


def test_incomplete_p5_is_not_recorded_as_valid():
    result = protocol_metadata("【待裁决】案件 A，共 2 项。请逐项回复。证据：有；成员意见：核对")
    assert result["protocol"] == "P5" and result["valid"] is False


def test_per_check_fingerprints_survive_redaction_without_business_content(tmp_path):
    writer = Trajectory(tmp_path / "stamps.jsonl", [])
    stamp = "1" * 64
    writer.write("tool_result", result_metadata({"ok": True, "data": {
        "facts_hash": stamp, "check_stamps": {"C-USE-001": stamp, "borrower": "原文不能出现在轨迹"}}}))
    data = json.loads(writer.path.read_text())["data"]
    assert data["facts_hash"] == stamp
    assert data["check_stamps"] == {"C-USE-001": stamp}
    assert "原文" not in writer.path.read_text()


async def test_actual_sdk_context_eviction_retains_user_instructions(tmp_path):
    from openjiuwen.core.context_engine import ContextEngine
    from openjiuwen.core.context_engine.token.string_length_counter import StringLengthCounter
    from openjiuwen.core.foundation.llm import AssistantMessage, UserMessage

    from loanreview.harness.inject import CompressionInjectionRail

    engine = ContextEngine()
    context = await engine.create_context(token_counter=StringLengthCounter(), history_messages=[
        UserMessage(content="真实用户要求只处理本案"), AssistantMessage(content="已完成的历史进度")])
    writer = Trajectory(tmp_path / "compression.jsonl", [])
    rail = CompressionInjectionRail(2, "doc_clerk", writer)
    inputs = ModelCallInputs(model_context=context, react_iteration=1)
    await rail.before_model_call(SimpleNamespace(inputs=inputs))
    assert not rail.applied
    inputs.react_iteration = 2
    await rail.before_model_call(SimpleNamespace(inputs=inputs))
    assert rail.applied and len(context.get_messages()) == 2
    assert context.get_messages()[0].content == "真实用户要求只处理本案"
    assert "case_overview" in context.get_messages()[1].content
    await rail.before_model_call(SimpleNamespace(inputs=inputs))
    assert len(writer.path.read_text().splitlines()) == 1


def test_combined_sdk_and_tool_budget_is_counted_once(tmp_path):
    from loanreview.config import Settings
    from loanreview.harness.budget import BudgetCheckpoint
    from loanreview.store.db import transaction
    from loanreview.store.models import RunRow
    from loanreview.store.repository import Repository

    repo = Repository(Settings(_env_file=None, var_dir=tmp_path / "state",
                               db_url=f"sqlite:///{tmp_path}/usage.db", swarm_token_budget=100))
    with transaction(repo.engine) as session:
        session.add(RunRow(run_id="synthetic", case_id="A", requested_mode="agents", mode="agents",
                           status="running", started_at="synthetic", facts_hash="", policy_snapshot="[]"))
    control = RunControl(100)
    checkpoint = BudgetCheckpoint(repo, "synthetic", control)
    control.add_usage(SimpleNamespace(input_tokens=20, output_tokens=10, total_tokens=30))
    checkpoint()
    checkpoint()
    assert checkpoint.totals() == (20, 10)
    repo.record_swarm_usage("synthetic", 60, 10)
    checkpoint()
    assert checkpoint.totals() == (80, 20) and control.failed.is_set()
