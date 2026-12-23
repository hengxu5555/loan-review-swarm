"""ORC-R4.2/R5.2: role-card capabilities and shared verified model usage."""

import json
from typing import Any

from openjiuwen.core.foundation.llm.schema.message import ToolMessage
from openjiuwen.core.single_agent.rail.base import AgentCallbackContext, AgentRail, ModelCallInputs, ToolCallInputs
from openjiuwen.harness.schema.build_context import BuildContext
from openjiuwen.harness.schema.deep_agent_spec import register_rail_provider

from loanreview.harness.confirmation import ASK_TOOLS
from loanreview.harness.observability import protocol_metadata, result_metadata, tool_metadata
from loanreview.harness.roles import RoleCard
from loanreview.harness.trajectory import Trajectory
from loanreview.swarm.control import RunControl

_INVALID_ARGUMENTS = {"__lr_rejected__": "E_TOOL_JSON"}


class RoleGuard(AgentRail):
    priority = 1000

    def __init__(
        self, member: str, cards: dict[str, RoleCard], control: RunControl, tasks: list[dict[str, Any]],
        trajectory: Trajectory | None = None, single_mode: bool = False,
    ) -> None:
        self.member, self.cards, self.control = member, cards, control
        self.tasks = {task["task_id"]: task for task in tasks}
        self.trajectory, self.single_mode = trajectory, single_mode

    def observe(self, kind: str, data: dict[str, Any]) -> None:
        if self.trajectory is not None:
            self.trajectory.write(kind, {**data, "member_name": self.member})

    def _create_graph(self, args: dict[str, Any]) -> bool:
        values = args.get("tasks")
        if (
            self.control.created
            or not isinstance(values, list)
            or len(values) != len(self.tasks)
            or any(not isinstance(value, dict) for value in values)
            or {value.get("task_id") for value in values} != set(self.tasks)
        ):
            return False
        for task in values:
            expected = self.tasks[task["task_id"]]
            if (
                task.get("assignee") != expected["assignee"]
                or task.get("depends_on", []) != expected.get("depends_on", [])
                or task.get("depended_by", [])
                or task.get("max_review_rounds", 2) != 2
            ):
                return False
            reviews = task.get("reviewer", [])
            if (
                not isinstance(reviews, list)
                or any(not isinstance(item, dict) for item in reviews)
                or sorted(item.get("type", "") for item in reviews)
                != sorted(item["type"] for item in expected.get("reviewer", []))
            ):
                return False
        self.control.created = True
        self.control.task_records = {
            task["task_id"]: {"task_id": task["task_id"], "assignee": task["assignee"],
                "depends_on": task.get("depends_on", []), "max_review_rounds": task.get("max_review_rounds", 2),
                "reviewer_types": [reviewer["type"] for reviewer in task.get("reviewer", [])]}
            for task in values
        }
        return True

    async def before_model_call(self, ctx: AgentCallbackContext) -> None:
        if self.control.usage_checkpoint is not None:
            self.control.usage_checkpoint()
        last_input = self.control.last_input_tokens.get(self.member)
        remaining = self.control.remaining_tokens
        if (isinstance(ctx.inputs, ModelCallInputs) and not self.control.closed and not self.control.failed.is_set()
                and last_input is not None and last_input > remaining):
            # A conservative forecast, not a reservation or a usage charge.
            self.control.fail(
                f"停止下一轮模型调用：本角色上次输入 {last_input} token 已超过共享剩余额度 {remaining} token"
            )
        if isinstance(ctx.inputs, ModelCallInputs) and ctx.inputs.tools is not None:

            def tool_name(tool: Any) -> str:
                if isinstance(tool, dict):
                    return str(tool.get("name", tool.get("function", {}).get("name", "")))
                return str(getattr(tool, "name", ""))

            card = self.cards.get(self.member)
            allowed = {f"mcp_lr_{name}" for name in card.tools} if card else set()
            if not self.single_mode:
                allowed.add("view_task")
                if card is None:
                    allowed.add("verify_task")
                else:
                    allowed.add("send_message")
                    if card.role_type == "leader":
                        allowed.update({"create_task", "update_task"})
                    else:
                        allowed.add("member_complete_task")
            ctx.inputs.tools = [tool for tool in ctx.inputs.tools if tool_name(tool) in allowed]
        if self.control.closed or self.control.failed.is_set():
            ctx.request_force_finish({"reason": self.control.reason or "运行预算或状态已停止"})

    async def after_model_call(self, ctx: AgentCallbackContext) -> None:
        if isinstance(ctx.inputs, ModelCallInputs):
            # DashScope validates past function arguments on the next request.
            # Substitute a rejection marker (never a usable call) before SDK
            # history captures malformed JSON. The tool rail below denies it.
            for call in getattr(ctx.inputs.response, "tool_calls", None) or []:
                if isinstance(getattr(call, "arguments", None), str):
                    try:
                        json.loads(call.arguments)
                    except ValueError:
                        call.arguments = json.dumps(_INVALID_ARGUMENTS)
            usage = getattr(ctx.inputs.response, "usage_metadata", None)
            prior_total = self.control.tokens_in + self.control.tokens_out
            self.control.add_usage(usage)
            if self.control.tokens_in + self.control.tokens_out > prior_total:
                # add_usage accepted this response's verified actual usage.
                # Keep it by role across Rail recreation and stage changes.
                self.control.last_input_tokens[self.member] = usage.input_tokens
            self.observe("model_call", {
                "input_tokens": getattr(usage, "input_tokens", None),
                "output_tokens": getattr(usage, "output_tokens", None),
                "call_id": ctx.inputs.context_usage_request_id,
                "react_iteration": ctx.inputs.react_iteration,
            })
            content = getattr(ctx.inputs.response, "content", None)
            protocol = protocol_metadata(content) if isinstance(content, str) else None
            if protocol:
                self.observe("protocol", protocol)
            if self.control.usage_checkpoint is not None:
                self.control.usage_checkpoint()

    async def before_tool_call(self, ctx: AgentCallbackContext) -> None:
        if self.control.usage_checkpoint is not None:
            self.control.usage_checkpoint()
        allowed = False
        if isinstance(ctx.inputs, ToolCallInputs) and not self.control.closed and not self.control.failed.is_set():
            name, args = ctx.inputs.tool_name, ctx.inputs.tool_args
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = None
            card = self.cards.get(self.member)
            call_id = getattr(ctx.inputs.tool_call, "id", None)
            tool = name.removeprefix("mcp_lr_") if isinstance(name, str) else ""
            if args == _INVALID_ARGUMENTS:
                args = None
            if (not isinstance(args, dict) and card and name == f"mcp_lr_{tool}" and tool in card.tools
                    and tool not in ASK_TOOLS and call_id and isinstance(getattr(ctx, "extra", None), dict)):
                # SDK 0.1.22 consumes this per-call rejection before dispatch (TeamGoalRail).
                # Never repair a malformed call or release an unvalidated actor to MCP.
                self.observe("tool_call", {"tool_name": name, "ok": False, "code": "E_TOOL_JSON",
                                           "call_id": call_id, "react_iteration": ctx.inputs.react_iteration})
                ctx.extra.setdefault("_skip_tool_calls", {})[str(call_id)] = True
                error = {"code": "E_TOOL_JSON", "message": "参数不是合法 JSON 对象，本次未执行。请用双引号、"
                         "英文逗号和严格 JSON 重新提交单个调用。列表过长时拆分提交。"}
                ctx.inputs.tool_result = {"ok": False, "error": error}
                ctx.inputs.tool_msg = ToolMessage(content=json.dumps(ctx.inputs.tool_result, ensure_ascii=False),
                                                 tool_call_id=str(call_id))
                return
            if isinstance(args, dict):
                if name.startswith("mcp_lr_") and card is not None:
                    allowed = name.removeprefix("mcp_lr_") in card.tools and (
                        "actor" not in args or args["actor"] == card.id
                    )
                elif card is not None and not self.single_mode:
                    allowed = name == "view_task"
                    if name == "send_message":
                        # Scheduled peer messaging also exposes SDK broadcast and
                        # multicast. Our handoffs have a single, known recipient.
                        to = args.get("to")
                        allowed = ("targets" not in args and isinstance(to, str)
                                   and (to in self.cards or to in {"leader", "user"}))
                    if name == "member_complete_task":
                        allowed = self.tasks.get(args.get("task_id", ""), {}).get("assignee") == card.id
                    if card.role_type == "leader":
                        if name == "create_task":
                            allowed = self._create_graph(args)
                        elif name == "update_task":
                            allowed = args.get("task_id") in self.tasks and set(args) <= {"task_id", "title", "content"}
                else:
                    allowed = not self.single_mode and name in {"view_task", "verify_task"}
                self.observe("tool_call", {**tool_metadata(name, args), "ok": allowed,
                    "code": "" if allowed else "E_ACTOR",
                    "call_id": getattr(ctx.inputs.tool_call, "id", ""),
                    "react_iteration": ctx.inputs.react_iteration})
                if name == "create_task" and allowed:
                    for task in args["tasks"]:
                        self.observe("task_graph_requested", {**task,
                            "reviewer_types": [r["type"] for r in task.get("reviewer", [])]})
                        protocol = protocol_metadata(task.get("content", ""))
                        if protocol:
                            self.observe("protocol", protocol)
                for key in ("content", "note", "result", "message"):
                    if isinstance(args.get(key), str) and name in {"send_message", "member_complete_task"}:
                        protocol = protocol_metadata(args[key])
                        if protocol:
                            self.observe("protocol", protocol)
        if not allowed:
            self.control.fail("工具调用超出角色卡权限")
            ctx.request_force_finish({"reason": "工具调用超出角色卡权限"})

    async def after_tool_call(self, ctx: AgentCallbackContext) -> None:
        if isinstance(ctx.inputs, ToolCallInputs):
            self.observe("tool_result", {"tool_name": ctx.inputs.tool_name,
                "call_id": getattr(ctx.inputs.tool_call, "id", ""),
                **result_metadata(ctx.inputs.tool_result)})


def _factory(params: dict[str, Any], context: BuildContext) -> RoleGuard:
    cards = context.extras.get("loanreview_role_cards")
    control = context.extras.get("loanreview_control")
    tasks = context.extras.get("loanreview_task_graph")
    if not isinstance(cards, dict) or not isinstance(control, RunControl) or not isinstance(tasks, list):
        raise ValueError("角色或预算上下文缺失")
    return RoleGuard(context.member_name or "", cards, control, tasks,
        context.extras.get("loanreview_trajectory"), bool(context.extras.get("loanreview_single_mode")))


def register_guard() -> None:
    register_rail_provider("loanreview.role_guard", _factory)
