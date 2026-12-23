"""Trusted callbacks run before model/tool operations, including temporary reviewers."""

import asyncio
import json
from pathlib import Path
from typing import Any

from openjiuwen.core.single_agent.prompts.builder import PromptSection
from openjiuwen.core.single_agent.rail.base import (
    AgentCallbackContext,
    AgentRail,
    ModelCallInputs,
    ToolCallInputs,
)
from openjiuwen.harness.schema.build_context import BuildContext
from openjiuwen.harness.schema.deep_agent_spec import register_rail_provider

from loanreview.swarm.control import RunControl


class RunGuard(AgentRail):
    priority = 1000

    def __init__(self, control: RunControl, member: str) -> None:
        self.control = control
        self.member = member

    def _stop(self, ctx: AgentCallbackContext) -> None:
        ctx.request_force_finish({"reason": "本次蜂群操作已停止，请查看审核工作台"})

    async def before_model_call(self, ctx: AgentCallbackContext) -> None:
        if self.control.closed or self.control.failed.is_set():
            self._stop(ctx)
            return
        if self.member in {"verifier_1", "challenger_1"}:
            builder = getattr(ctx.agent, "system_prompt_builder", None)
            if builder is None:
                self.control.fail("临时复核员缺少可信证据上下文入口")
                self._stop(ctx)
                return
            instructions = (Path(__file__).parent / "prompts" / "_reviewer.md").read_text(encoding="utf-8")
            content = instructions + "\n<review_data>\n" + json.dumps(
                self.control.review_packets, ensure_ascii=False,
            ) + "\n</review_data>"
            builder.add_section(PromptSection(name="loanreview_review_evidence", content={"cn": content}, priority=110))

    async def after_model_call(self, ctx: AgentCallbackContext) -> None:
        if isinstance(ctx.inputs, ModelCallInputs):
            self.control.add_usage(getattr(ctx.inputs.response, "usage_metadata", None))
            if self.control.failed.is_set():
                self._stop(ctx)

    async def before_tool_call(self, ctx: AgentCallbackContext) -> None:
        if not isinstance(ctx.inputs, ToolCallInputs):
            self.control.fail("蜂群工具回调格式不受支持")
            self._stop(ctx)
            return
        args = ctx.inputs.tool_args
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except (TypeError, ValueError):
                args = None
        try:
            allowed = isinstance(args, dict) and self.control.allow_tool(self.member, ctx.inputs.tool_name, args)
        except (KeyError, TypeError, ValueError):
            allowed = False
        if not allowed:
            self.control.fail("蜂群工具调用超出成员权限或固定任务图")
            self._stop(ctx)
            return
        if self.member != "condition_analyst" and ctx.inputs.tool_name in {
            "mcp_loan-review_rules_run", "mcp_loan-review_semantic_judge",
        }:
            # contract/payment are parallel task nodes but must not write findings
            # before conditions have been saved and frozen by the condition task.
            await asyncio.wait_for(self.control.conditions_ready.wait(), timeout=300)
            if self.control.closed or self.control.failed.is_set():
                self._stop(ctx)

    async def after_tool_call(self, ctx: AgentCallbackContext) -> None:
        if not isinstance(ctx.inputs, ToolCallInputs):
            return
        args = ctx.inputs.tool_args
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except (ValueError, TypeError):
                return
        if isinstance(args, dict):
            self.control.capture_tool(self.member, ctx.inputs.tool_name, args, ctx.inputs.tool_result)
            if self.control.failed.is_set():
                self._stop(ctx)


def _guard_factory(params: dict[str, Any], context: BuildContext) -> RunGuard:
    control = context.extras.get("loanreview_control")
    if not isinstance(control, RunControl):
        raise ValueError("蜂群运行上下文丢失，拒绝无护栏启动")
    return RunGuard(control, context.member_name or "")


def register_guard() -> None:
    register_rail_provider("loanreview.run_guard", _guard_factory)
