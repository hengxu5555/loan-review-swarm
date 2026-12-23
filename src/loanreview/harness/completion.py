"""FIN-T13: native outer-loop completion with the existing shared ledger.

No goal manager or completion promise is installed: model text cannot establish
business completion. Inner ReAct iterations, host deadlines and pre-request
budget checkpoints remain mandatory, including single-role and Flow invocations.
"""

from typing import Any

from openjiuwen.harness.rails.task_completion_rail import TaskCompletionRail
from openjiuwen.harness.schema.build_context import BuildContext
from openjiuwen.harness.schema.deep_agent_spec import register_rail_provider
from openjiuwen.harness.schema.stop_condition import StopConditionEvaluator, StopEvaluationContext

from loanreview.swarm.control import RunControl


class SharedLedgerStop(StopConditionEvaluator):  # type: ignore[misc]  # SDK ships no py.typed
    def __init__(self, control: RunControl):
        self.control = control

    def should_stop(self, ctx: StopEvaluationContext) -> bool:
        if self.control.usage_checkpoint is not None:
            self.control.usage_checkpoint()
        return self.control.closed or self.control.failed.is_set()


class MarkLimitStop(StopConditionEvaluator):  # type: ignore[misc]
    def __init__(self, control: RunControl, delegate: StopConditionEvaluator):
        self.control, self.delegate = control, delegate

    def should_stop(self, ctx: StopEvaluationContext) -> bool:
        stopped = bool(self.delegate.should_stop(ctx))
        if stopped:
            self.control.fail(f"SDK任务循环达到限制：{self.delegate.name}")
        return stopped


class LedgerTaskCompletionRail(TaskCompletionRail):  # type: ignore[misc]
    def __init__(self, control: RunControl, *, max_rounds: int, timeout_seconds: float):
        if max_rounds < 1 or not 0 < timeout_seconds <= 900:
            raise ValueError("任务循环停止限制无效")
        super().__init__(max_rounds=max_rounds, timeout_seconds=timeout_seconds)
        self.control = control

    def build_evaluators(self) -> list[StopConditionEvaluator]:
        # Read committed judge/VLM + agent costs first. SDK-local token_usage
        # excludes other members and must never replace the shared ledger.
        return [
            SharedLedgerStop(self.control),
            *[MarkLimitStop(self.control, item) for item in super().build_evaluators()],
        ]


def completion_rail(control: RunControl, *, max_rounds: int, timeout_seconds: float) -> TaskCompletionRail:
    return LedgerTaskCompletionRail(control, max_rounds=max_rounds, timeout_seconds=timeout_seconds)


def _factory(params: dict[str, Any], context: BuildContext) -> TaskCompletionRail:
    control = context.extras.get("loanreview_control")
    if not isinstance(control, RunControl):
        raise ValueError("完成轨道缺少共享运行账本")
    return completion_rail(control, max_rounds=params["max_rounds"], timeout_seconds=params["timeout_seconds"])


def register_completion() -> None:
    register_rail_provider("loanreview.task_completion", _factory)
