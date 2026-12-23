from typing import Any

from loanreview import semantic
from loanreview.rules.registry import all_specs

from .graders import (
    conditions,
    context,
    evidence,
    explanation,
    extraction,
    hitl,
    outcome,
    protocol,
    review_cycles,
    trajectory,
)


def score_case(
    state: dict[str, Any] | None, artifacts: dict[str, Any], events: list[dict[str, Any]], run: dict[str, Any]
) -> dict[str, Any]:
    _ = semantic
    scores = outcome.grade(state, artifacts["truth"], {key: spec.severity.value for key, spec in all_specs().items()})
    scores.update(extraction.grade(state, artifacts))
    scores.update(extraction.submission_acceptance(state, artifacts.get("manifest", {})))
    scores.update(evidence.grade(state, artifacts["truth"]))
    scores.update(conditions.grade(state, artifacts["truth"]))
    scores.update(trajectory.grade(state, events, run))
    scores.update(hitl.grade(state, events))
    scores.update(protocol.grade(events))
    scores.update(review_cycles.grade(events))
    scores.update(context.grade(events, len(state["documents"]) if state and state.get("documents") else None))
    notes = [
        {"case_id": (state or {})["case_id"], "finding": finding, "note": annotation}
        for finding in (state or {}).get("findings") or []
        for annotation in finding.get("annotations", [])
    ]
    scores.update(explanation.grade(notes))
    return scores
