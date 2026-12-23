from typing import Any

from .common import Metric, normalized, ratio, unobserved


def _matching(edges: list[list[int]]) -> int:
    assigned: dict[int, int] = {}

    def augment(left: int, seen: set[int]) -> bool:
        for right in edges[left]:
            if right in seen:
                continue
            seen.add(right)
            if right not in assigned or augment(assigned[right], seen):
                assigned[right] = left
                return True
        return False

    return sum(augment(left, set()) for left in range(len(edges)))


def grade(state: dict[str, Any] | None, truth: dict[str, Any]) -> dict[str, Metric]:
    names = ["condition_recall", "condition_mapping_accuracy"]
    if state is None or state.get("conditions") is None or "expected_conditions" not in truth:
        return unobserved(names, "缺少条件观测或独立条件答案")
    expected, candidates = truth["expected_conditions"], state["conditions"]
    edges = [
        [
            index
            for index, condition in enumerate(candidates)
            if item.get("keywords")
            and all(normalized(word) in normalized(condition.get("text", "")) for word in item["keywords"])
        ]
        for item in expected
    ]
    mapped = [
        [
            index
            for index in edges[left]
            if candidates[index].get("category") == item["category"]
            and candidates[index].get("bound_check_id") == item.get("bound_check_id")
        ]
        for left, item in enumerate(expected)
    ]
    return {
        "condition_recall": ratio(_matching(edges), len(expected)),
        "condition_mapping_accuracy": ratio(_matching(mapped), len(expected)),
    }
