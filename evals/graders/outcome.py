"""EVL-R4.2: deferred failure is detected, but never counted as passed."""

from typing import Any

from .common import Metric, metric, ratio, unobserved

NAMES = [
    "verdict_accuracy",
    "check_recall",
    "check_precision",
    "blocker_false_releases",
    "needs_human_rate",
    "excess_needs_human",
    "check_accuracy",
    "check_coverage",
]
ORDER = {"not_applicable": 0, "pass": 1, "warn": 2, "needs_human": 3, "fail": 4}


def grade(state: dict[str, Any] | None, truth: dict[str, Any], severities: dict[str, str]) -> dict[str, Metric]:
    if state is None or state.get("findings") is None:
        return unobserved(NAMES, "未运行或未导出结论")
    expected = truth.get("expected_findings", [])
    if not expected:
        return unobserved(NAMES, "缺少检查项答案")
    pairs = []
    for item in expected:
        findings = [
            f
            for f in state["findings"]
            if f["check_id"] == item["check_id"]
            and (item.get("subject_key") is None or f.get("subject_key", "case") == item["subject_key"])
        ]
        status = max((f["status"] for f in findings), key=lambda value: ORDER[value], default=None)
        pairs.append((item, status))
    failures = [(item, status) for item, status in pairs if item["status"] == "fail"]
    predicted = [(item, status) for item, status in pairs if status == "fail"]
    pending = [(item, status) for item, status in pairs if status == "needs_human"]
    report = state.get("report")
    return {
        "verdict_accuracy": metric(
            report["verdict"] == truth["expected_verdict"] if report else None, reason="尚无意见书，不能猜测最终结论"
        ),
        "check_recall": ratio(sum(status in {"fail", "needs_human"} for _, status in failures), len(failures)),
        "check_precision": ratio(sum(item["status"] == "fail" for item, _ in predicted), len(predicted)),
        "blocker_false_releases": metric(
            sum(status == "pass" and severities.get(item["check_id"]) == "blocker" for item, status in failures)
        ),
        "needs_human_rate": ratio(len(pending), len(expected)),
        "excess_needs_human": metric(sum(not item.get("human_ok", False) for item, _ in pending)),
        "check_accuracy": ratio(
            sum(
                status == item["status"] or (status == "needs_human" and item.get("human_ok", False))
                for item, status in pairs
            ),
            len(expected),
        ),
        "check_coverage": ratio(sum(status is not None for _, status in pairs), len(expected)),
    }
