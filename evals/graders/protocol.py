"""P1/P2/P3/P5 format validation; runtime can emit only the resulting boolean."""

from typing import Any

from loanreview.harness.protocol import PATTERNS as PATTERNS
from loanreview.harness.protocol import validate_message as validate_message

from .common import Metric, observations, ratio


def grade(events: list[dict[str, Any]]) -> dict[str, Metric]:
    samples = [event for event in observations(events, "protocol") if event.get("protocol") in {"P1", "P2", "P3", "P5"}]
    valid = [event for event in samples if type(event.get("valid")) is bool]
    return {
        "protocol_compliance": ratio(
            sum(event["valid"] for event in valid), len(valid), "未采集协议结构校验结果；不保存正文也不能假设合规"
        )
    }
