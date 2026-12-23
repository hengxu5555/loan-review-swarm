"""Transparent check-level metrics; deferred decisions are counted separately."""

from __future__ import annotations

from loanreview.schemas.common import CheckKind, FindingStatus, Severity
from loanreview.schemas.document import Document
from loanreview.schemas.finding import CheckSpec, Finding
from loanreview.schemas.report import GroundTruth, Verdict

_ORDER = {
    FindingStatus.NOT_APPLICABLE: 0,
    FindingStatus.PASS: 1,
    FindingStatus.WARN: 2,
    FindingStatus.NEEDS_HUMAN: 3,
    FindingStatus.FAIL: 4,
}


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def manual_counts(findings: list[Finding], specs: dict[str, CheckSpec]) -> dict:
    pending = [finding for finding in findings if finding.status == FindingStatus.NEEDS_HUMAN]
    return {
        "needs_human": len(pending),
        "needs_human_checks": len({finding.check_id for finding in pending}),
        "needs_human_semantic": sum(specs[finding.check_id].kind == CheckKind.SEMANTIC for finding in pending),
        "needs_human_visual": sum(specs[finding.check_id].kind == CheckKind.VISUAL for finding in pending),
        "needs_human_deterministic": sum(
            specs[finding.check_id].kind == CheckKind.DETERMINISTIC for finding in pending
        ),
        "needs_human_by_check": {
            key: sum(finding.check_id == key for finding in pending) for key in sorted({f.check_id for f in pending})
        },
    }


def case_metrics(
    truth: GroundTruth,
    findings: list[Finding],
    specs: dict[str, CheckSpec],
    documents: list[Document],
    verdict: Verdict,
) -> dict:
    actual: dict[str, FindingStatus] = {}
    for finding in findings:
        if _ORDER[finding.status] > _ORDER.get(actual.get(finding.check_id), -1):
            actual[finding.check_id] = finding.status
    expected = {item.check_id: item.status for item in truth.expected_findings}
    failures = {key for key, status in expected.items() if status == FindingStatus.FAIL}
    predicted_fails = {key for key, status in actual.items() if status == FindingStatus.FAIL}
    detected = {key for key in failures if actual.get(key) in {FindingStatus.FAIL, FindingStatus.NEEDS_HUMAN}}
    doc_types = {doc.doc_id: doc.doc_type for doc in documents}
    evidence_trials = [
        item for item in truth.expected_findings if item.status == FindingStatus.FAIL and item.page is not None
    ]
    evidence_hits = sum(
        any(
            finding.check_id == item.check_id
            and finding.status in {FindingStatus.FAIL, FindingStatus.NEEDS_HUMAN}
            and any(
                e.page == item.page and (item.doc_type is None or doc_types.get(e.doc_id) == item.doc_type)
                for e in finding.evidence
            )
            for finding in findings
        )
        for item in evidence_trials
    )
    blocker_releases = sum(
        actual.get(key) == FindingStatus.PASS and key in specs and specs[key].severity == Severity.BLOCKER
        for key in failures
    )
    return {
        "expected_failures": len(failures),
        "detected_failures": len(detected),
        "predicted_failures": len(predicted_fails),
        "true_positive_failures": len(failures & predicted_fails),
        "blocker_false_releases": blocker_releases,
        "uncovered_expected_checks": sorted(set(expected) - set(actual)),
        **manual_counts(findings, specs),
        "evidence_trials": len(evidence_trials),
        "evidence_hits": evidence_hits,
        "verdict_correct": verdict == truth.expected_verdict,
        "expected_verdict": truth.expected_verdict.value,
        "actual_verdict": verdict.value,
        "actual_checks": {key: value.value for key, value in actual.items()},
    }


def summarize(cases: list[dict]) -> dict:
    def total(key: str) -> int:
        return sum(case["checks"].get(key, 0) for case in cases)

    checked_cases = sum(bool(case["checks"]) for case in cases)
    classify_total = sum(case["classification"]["total"] for case in cases)
    fields_total = sum(case["extraction"]["total"] for case in cases)
    return {
        "case_count": len(cases),
        "classification_total": classify_total,
        "classification_correct": sum(case["classification"]["correct"] for case in cases),
        "digital_field_total": fields_total,
        "digital_field_correct": sum(case["extraction"]["correct"] for case in cases),
        "expected_failure_checks": total("expected_failures"),
        "detected_failure_checks": total("detected_failures"),
        "predicted_failure_checks": total("predicted_failures"),
        "evidence_trials": total("evidence_trials"),
        "evidence_hits": total("evidence_hits"),
        "mean_needs_human_checks": ratio(total("needs_human_checks"), checked_cases),
        "visual_fields_unmeasured": sum(
            case["checks"].get("needs_human_by_check", {}).get("C-CON-005", 0) for case in cases
        ),
        "classification_accuracy": ratio(sum(case["classification"]["correct"] for case in cases), classify_total),
        "digital_field_accuracy": ratio(sum(case["extraction"]["correct"] for case in cases), fields_total),
        "scanned_field_accuracy": None,
        "check_recall": ratio(total("detected_failures"), total("expected_failures")),
        "check_precision": ratio(total("true_positive_failures"), total("predicted_failures")),
        "blocker_false_releases": total("blocker_false_releases"),
        "uncovered_expected_checks": sum(len(case["checks"].get("uncovered_expected_checks", [])) for case in cases),
        "evidence_page_hit_rate": ratio(total("evidence_hits"), total("evidence_trials")),
        "verdict_accuracy": ratio(total("verdict_correct"), checked_cases),
        "mean_needs_human": ratio(total("needs_human"), checked_cases),
        "mean_needs_human_semantic": ratio(total("needs_human_semantic"), checked_cases),
        "mean_needs_human_visual": ratio(total("needs_human_visual"), checked_cases),
        "total_seconds": sum(case["elapsed_seconds"] for case in cases),
        "tokens_in": 0,
        "tokens_out": 0,
    }
