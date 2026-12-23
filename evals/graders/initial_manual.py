"""Capture first actually observed pre-decision draft, never infer from final state."""
from typing import Any

from loanreview.rules.registry import all_specs


def capture(state: dict[str, Any]) -> dict[str, Any] | None:
    if not state.get("report") or state.get("decisions") or not isinstance(state.get("pending"), list):
        return None
    specs = all_specs()
    queue = state["pending"]
    return {"all": len(queue),
            "semantic": sum(item.get("check_id") in specs and specs[item["check_id"]].kind.value == "semantic"
                            for item in queue),
            "source": "first_officer_observed_draft"}
