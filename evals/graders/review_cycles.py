"""Observed SDK review-loop proxy, not a diagnosis of generic timeouts.

0.1.22 scheduler._settle_fail_or_escalate escalates a failed round at its
max_review_rounds. We count actual task_review_vote rounds, not repeated votes
or model prose. The proxy flags a failed vote at the recorded cap (risk of
review escalation), or a round beyond it. It does not assert scheduler deadlock.
"""
from typing import Any

from .common import metric


def grade(events: list[dict[str, Any]]) -> dict[str, Any]:
    limits: dict[str, int] = {}
    rounds: dict[str, set[int]] = {}
    failed: dict[str, set[int]] = {}
    for event in events:
        data = event.get("data", {})
        task = data.get("task_id")
        if not isinstance(task, str) or not task:
            continue
        if event.get("kind") == "task_created":
            cap = data.get("max_review_rounds")
            if type(cap) is int and cap >= 1:
                limits[task] = cap
        if event.get("kind") != "task_review_vote":
            continue
        number, decision = data.get("review_round"), data.get("decision")
        if type(number) is not int or number < 1 or decision not in {"pass", "fail"}:
            continue
        rounds.setdefault(task, set()).add(number)
        if decision == "fail":
            failed.setdefault(task, set()).add(number)
    observed = sorted(set(rounds) & set(limits))
    hits = [task for task in observed if max(rounds[task]) > limits[task]
            or any(number >= limits[task] for number in failed.get(task, set()))]
    details = {"definition": "实际失败票达到创建时轮次上限或实际轮次超限的任务占比；不是一般超时因果诊断",
               "threshold": .05, "task_ids": observed, "flagged_task_ids": hits,
               "missing_limit_task_ids": sorted(set(rounds) - set(limits))}
    return {
        "review_loop_rate": metric(len(hits) / len(observed) if observed else None,
            numerator=len(hits), denominator=len(observed), reason="缺少带上限的真实复核投票事件", details=details),
        "review_rounds_total": metric(sum(map(len, rounds.values())) if rounds else None,
            reason="未观测实际复核轮次"),
        "review_rounds_max": metric(max(map(max, rounds.values())) if rounds else None,
            reason="未观测实际复核轮次"),
    }
