"""ORC-R3.3: bind trusted SDK resume approval to one exact HTTP tool call."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Generator
from typing import Any

import httpx
from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall
from openjiuwen.core.single_agent.rail.base import AgentCallbackContext
from openjiuwen.harness.rails.interrupt.confirm_rail import ConfirmInterruptRail
from openjiuwen.harness.rails.interrupt.interrupt_base import ApproveResult, InterruptDecision

ASK_TOOLS = ("decision_record", "policy_activate", "report_finalize")
CONFIRMATION_HEADER = "X-LR-Confirmation"
Issuer = Callable[[str, str, str, dict[str, Any], str, str], str]
Snapshotter = Callable[[str, str, str, dict[str, Any]], str]


def canonical_args(args: dict[str, Any]) -> str:
    return json.dumps(args, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def args_hash(args: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_args(args).encode()).hexdigest()


class ConfirmationBroker:
    """In-memory handoff; server issuer/consumer provides durable replay defense."""

    def __init__(self, run_id: str, role: str, issuer: Issuer | None = None,
                 snapshotter: Snapshotter | None = None) -> None:
        self.run_id, self.role, self._issuer = run_id, role, issuer
        self._pending: dict[tuple[str, str], str] = {}
        self._interactions: set[str] = set()
        self._snapshotter = snapshotter
        self._requests: dict[str, tuple[str, str, str]] = {}
        self._rejected: set[tuple[str, str]] = set()

    def prepare(self, call: ToolCall) -> None:
        tool = call.name.removeprefix("mcp_lr_")
        arguments = json.loads(call.arguments)
        if (self.role != "chief_reviewer" or tool not in ASK_TOOLS or call.name != f"mcp_lr_{tool}"
                or not call.id or not isinstance(arguments, dict) or self._snapshotter is None):
            raise ValueError("缺少确认资源快照来源")
        key = (tool, args_hash(arguments))
        if key in self._rejected:
            raise ValueError("不得重试审核员已拒绝的相同调用")
        if call.id in self._requests:
            if self._requests[call.id][:2] != key:
                raise ValueError("确认中的工具参数已改变")
            return
        snapshot = self._snapshotter(self.run_id, self.role, tool, arguments)
        self._requests[call.id] = (*key, snapshot)

    def reject_call(self, call: ToolCall) -> None:
        self._rejected.add((call.name.removeprefix("mcp_lr_"), args_hash(json.loads(call.arguments))))

    def authorize(self, call: ToolCall) -> None:
        tool = call.name.removeprefix("mcp_lr_")
        if (self.role != "chief_reviewer" or call.name != f"mcp_lr_{tool}" or tool not in ASK_TOOLS
                or not call.id or call.id in self._interactions or self._issuer is None):
            raise ValueError("没有可验证的一次性审批来源")
        arguments = json.loads(call.arguments) if isinstance(call.arguments, str) else call.arguments
        if not isinstance(arguments, dict):
            raise ValueError("审批工具参数必须是对象")
        key = (tool, args_hash(arguments))
        prepared = self._requests.get(call.id)
        if key in self._pending or key in self._rejected or prepared is None or prepared[:2] != key:
            raise ValueError("同一调用已有待消费审批")
        nonce = self._issuer(self.run_id, self.role, tool, arguments, call.id, prepared[2])
        if not isinstance(nonce, str) or not nonce:
            raise ValueError("服务端未签发审批凭据")
        self._pending[key] = nonce
        self._interactions.add(call.id)

    def take(self, tool: str, arguments: dict[str, Any]) -> str | None:
        return self._pending.pop((tool, args_hash(arguments)), None)

    def close(self) -> None:
        self._pending.clear()
        self._interactions.clear()
        self._issuer = None
        self._snapshotter = None
        self._requests.clear()
        self._rejected.clear()


class StrictConfirmInterruptRail(ConfirmInterruptRail):
    """Keep SDK interrupts; forbid remembered consent and unsigned approvals."""

    def __init__(self, broker: ConfirmationBroker) -> None:
        super().__init__(tool_names=[f"mcp_lr_{tool}" for tool in ASK_TOOLS])
        self.broker = broker

    async def resolve_interrupt(
        self, ctx: AgentCallbackContext, tool_call: ToolCall | None, user_input: Any,
        auto_confirm_config: dict[str, Any] | None = None,
    ) -> InterruptDecision:
        # Ignore session remembered consent. Only the current tool call's
        # trusted resume input can unlock a new single-use capability.
        if user_input is not None and (
            not isinstance(user_input, dict) or type(user_input.get("approved")) is not bool
        ):
            return self.reject("确认回复格式无效；本次调用未执行")
        try:
            if tool_call is None:
                raise ValueError("缺少工具调用")
            if user_input is None:
                self.broker.prepare(tool_call)
            elif user_input["approved"] is False:
                self.broker.reject_call(tool_call)
        except (ValueError, TypeError):
            return self.reject("确认快照不可用或同一调用已被拒绝；本次调用未执行")
        decision = await super().resolve_interrupt(ctx, tool_call, user_input, auto_confirm_config=None)
        if isinstance(decision, ApproveResult):
            try:
                if tool_call is None:
                    raise ValueError("缺少工具调用")
                self.broker.authorize(tool_call)
            except (ValueError, TypeError):
                return self.reject("确认凭据缺失、已使用或参数不符；本次调用未执行")
        return decision


class ConfirmationAuth(httpx.Auth):
    requires_request_body = True

    def __init__(self, bearer: str, broker: ConfirmationBroker, endpoint_path: str) -> None:
        self._bearer, self._broker, self._path = bearer, broker, endpoint_path.rstrip("/")

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers.pop(CONFIRMATION_HEADER, None)
        request.headers["Authorization"] = f"Bearer {self._bearer}"
        if request.method == "POST" and request.url.path.rstrip("/") == self._path:
            try:
                body = json.loads(request.content)
                params = body.get("params", {}) if isinstance(body, dict) else {}
                if (isinstance(body, dict) and body.get("method") == "tools/call"
                        and isinstance(params, dict) and isinstance(params.get("arguments", {}), dict)):
                    nonce = self._broker.take(str(params.get("name", "")), params.get("arguments", {}))
                    if nonce is not None:
                        request.headers[CONFIRMATION_HEADER] = nonce
            except (TypeError, ValueError):
                pass
        yield request
