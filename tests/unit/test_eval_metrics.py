"""Manual work remains visible even when another subject in the check fails."""

from evals.metrics import manual_counts
from loanreview.rules.registry import all_specs
from loanreview.schemas import Finding, FindingStatus, Producer, Severity


def test_manual_count_keeps_visual_and_semantic_subjects_separate() -> None:
    def finding(check_id: str, subject: str, status: FindingStatus) -> Finding:
        return Finding(
            case_id="synthetic-metrics",
            check_id=check_id,
            subject_key=subject,
            status=status,
            severity=Severity.MAJOR,
            title="模拟计数",
            message="按对象保留人工待办",
            expected="必需签章与材料齐全",
            producer=Producer(kind="rule", name="synthetic-metrics"),
        )

    findings = [
        finding("C-CON-005", "signature", FindingStatus.FAIL),
        finding("C-CON-005", "borrower", FindingStatus.NEEDS_HUMAN),
        finding("C-CON-005", "counterparty", FindingStatus.NEEDS_HUMAN),
        finding("C-USE-002", "invoice-item", FindingStatus.NEEDS_HUMAN),
        finding("C-DOC-003", "license", FindingStatus.NEEDS_HUMAN),
    ]
    counts = manual_counts(findings, all_specs())
    assert counts["needs_human"] == 4
    assert counts["needs_human_checks"] == 3
    assert counts["needs_human_visual"] == 2
    assert counts["needs_human_semantic"] == 1
    assert counts["needs_human_deterministic"] == 1
    assert counts["needs_human_by_check"]["C-CON-005"] == 2
