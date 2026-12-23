"""CTX-R2: opt-in deterministic history eviction against the real SDK context.

This tests durable-state recovery, not the quality of a model-generated summary.
No model call, filesystem tool or extra factual answer is introduced.
"""

from openjiuwen.core.foundation.llm import UserMessage
from openjiuwen.core.single_agent.rail.base import AgentCallbackContext, AgentRail, ModelCallInputs
from openjiuwen.harness.schema.deep_agent_spec import register_rail_provider

from loanreview.harness.trajectory import Trajectory


class CompressionInjectionRail(AgentRail):
    priority = 900

    def __init__(self, iteration: int, role: str, trajectory: Trajectory | None = None):
        self.iteration, self.role, self.trajectory = iteration, role, trajectory
        self.applied = False

    async def before_model_call(self, ctx: AgentCallbackContext) -> None:
        if self.applied or self.iteration <= 0 or not isinstance(ctx.inputs, ModelCallInputs):
            return
        if ctx.inputs.react_iteration < self.iteration:
            return
        context = ctx.inputs.model_context
        if context is None:
            return
        messages = context.get_messages()
        # Keep user instructions, including actual human decisions, intact.
        # Drop assistant/tool history in complete groups (never orphan a result).
        kept = [message for message in messages if message.role in {"system", "user"}]
        if len(kept) == len(messages):
            return
        kept.append(UserMessage(content="评测注入：历史工作记录已压缩。先调用 case_overview 或 findings_list "
                                       "从持久状态恢复进度；不要重复录入已接受字段或重跑未过期检查。"))
        context.set_messages(kept)
        ctx.inputs.messages = context.get_messages()
        self.applied = True
        if self.trajectory is not None:
            self.trajectory.write("compression", {"member_name": self.role, "result": "deterministic_eviction",
                                                   "react_iteration": ctx.inputs.react_iteration})


def register_compression() -> None:
    def factory(params, context):
        return CompressionInjectionRail(params["iteration"], context.member_name or "",
                                         context.extras.get("loanreview_trajectory"))

    register_rail_provider("loanreview.compression_injection", factory)
