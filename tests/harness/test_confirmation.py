"""ORC-R3.3/R3.4/S9: real SDK interruption, trusted approval and exact HTTP binding."""

import json
from types import SimpleNamespace

import httpx
import pytest


def call(identifier="call-1", comment="保留原文待核实"):
    from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall

    return ToolCall(id=identifier, type="function", name="mcp_lr_decision_record", arguments=json.dumps({
        "finding": "F001", "action": "confirm", "actor": "chief_reviewer", "comment": comment,
    }, ensure_ascii=False))


async def test_real_confirm_interrupt_reject_and_no_implicit_or_replayed_authorization():
    from openjiuwen.core.single_agent.interrupt.response import ToolCallInterruptRequest
    from openjiuwen.harness.rails.interrupt.interrupt_base import ApproveResult, InterruptResult, RejectResult

    from loanreview.harness.confirmation import ConfirmationBroker, StrictConfirmInterruptRail

    issued = []

    def issue(*args):
        issued.append(args)
        return "test-one-time-nonce"
    broker = ConfirmationBroker("run-1", "chief_reviewer", issue, lambda *args: "resource-at-interrupt")
    rail = StrictConfirmInterruptRail(broker)
    ctx, tool_call = SimpleNamespace(), call()
    interrupted = await rail.resolve_interrupt(ctx, tool_call, None, {tool_call.name: True})
    assert isinstance(interrupted, InterruptResult) and issued == []
    # The SDK's real serialization used by __interaction__ retains every
    # exact argument and the call identity, so no unconditional approval is needed.
    payload = ToolCallInterruptRequest.from_tool_call(interrupted.request, tool_call).model_dump()
    assert payload["tool_call_id"] == "call-1" and payload["tool_name"] == tool_call.name
    assert json.loads(payload["tool_args"])["comment"] == "保留原文待核实"
    for answer in ({"approved": False}, {"approved": "yes"}, {"auto_confirm": True}):
        assert isinstance(await rail.resolve_interrupt(ctx, tool_call, answer), RejectResult)
    assert issued == []
    assert isinstance(await rail.resolve_interrupt(ctx, tool_call, {"approved": True}), RejectResult)
    tool_call = call("call-2", "新的明确人工裁决内容")
    assert isinstance(await rail.resolve_interrupt(ctx, tool_call, None), InterruptResult)
    assert isinstance(await rail.resolve_interrupt(ctx, tool_call, {"approved": True}), ApproveResult)
    assert len(issued) == 1 and issued[0][2] == "decision_record"
    assert isinstance(await rail.resolve_interrupt(ctx, tool_call, {"approved": True}), RejectResult)
    assert len(issued) == 1
    # Remembered approval cannot authorize a subsequent call.
    assert isinstance(await rail.resolve_interrupt(ctx, call("call-3", "其他待确认内容"), None,
                                                  {tool_call.name: True}), InterruptResult)


async def test_missing_issuer_or_member_role_cannot_approve():
    from openjiuwen.harness.rails.interrupt.interrupt_base import RejectResult

    from loanreview.harness.confirmation import ConfirmationBroker, StrictConfirmInterruptRail

    for broker in (ConfirmationBroker("run", "chief_reviewer"),
                   ConfirmationBroker("run", "doc_clerk", lambda *args: "invalid")):
        rail = StrictConfirmInterruptRail(broker)
        assert isinstance(await rail.resolve_interrupt(SimpleNamespace(), call(), {"approved": True}), RejectResult)


def test_http_nonce_is_private_exact_and_single_use():
    from loanreview.harness.confirmation import CONFIRMATION_HEADER, ConfirmationAuth, ConfirmationBroker

    broker = ConfirmationBroker("run", "chief_reviewer", lambda *args: "private-nonce", lambda *args: "snapshot")
    broker.prepare(call())
    broker.authorize(call())
    auth = ConfirmationAuth("private-bearer", broker, "/r/chief_reviewer/mcp")

    def request(tool_call, path="/r/chief_reviewer/mcp"):
        req = httpx.Request("POST", "http://test" + path, json={"jsonrpc": "2.0", "id": 1,
                            "method": "tools/call", "params": {"name": "decision_record",
                            "arguments": json.loads(tool_call.arguments)}},
                            headers={CONFIRMATION_HEADER: "model-forged"})
        return next(auth.auth_flow(req))
    assert CONFIRMATION_HEADER not in request(call(comment="篡改参数")).headers
    assert CONFIRMATION_HEADER not in request(call(), "/r/doc_clerk/mcp").headers
    accepted = request(call())
    assert accepted.headers[CONFIRMATION_HEADER] == "private-nonce"
    assert accepted.headers["Authorization"] == "Bearer private-bearer"
    assert b"private-nonce" not in accepted.content and b"private-bearer" not in accepted.content
    assert CONFIRMATION_HEADER not in request(call()).headers
    broker.close()
    with pytest.raises(ValueError):
        broker.authorize(call("call-2"))
