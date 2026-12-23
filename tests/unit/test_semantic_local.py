from datetime import date

from loanreview.schemas import (
    ApprovalCondition,
    ApprovalFacts,
    CaseFacts,
    DrawdownFacts,
    Evidence,
    FindingStatus,
    LoanContractFacts,
    SealFacts,
)
from loanreview.semantic import run_semantic


def test_no_model_never_guesses_purpose_similarity() -> None:
    def purpose(value: str, doc: str) -> dict[str, object]:
        return {"value": value, "evidence": Evidence(doc_id=doc, page=1, text=value)}

    facts = CaseFacts(
        case_id="sim",
        review_date=date(2026, 1, 1),
        documents=[],
        approval=ApprovalFacts(doc_id="a", purpose=purpose("钢材采购", "a")),
        loan_contracts=[LoanContractFacts(doc_id="l", version_label="signed", purpose=purpose("钢材采购", "l"))],
        drawdown=DrawdownFacts(doc_id="d", purpose=purpose("钢材采购", "d")),
    )
    assert run_semantic(facts, ["C-USE-001"])[0].status == FindingStatus.PASS
    facts.drawdown.purpose.value = "金属材料购入"
    result = run_semantic(facts, ["C-USE-001"])[0]
    assert result.status == FindingStatus.NEEDS_HUMAN and result.confidence == 0


def test_unparsed_approval_and_low_confidence_conditions_escalate() -> None:
    evidence = Evidence(doc_id="a", page=1, text="提供原件")
    facts = CaseFacts(
        case_id="sim",
        review_date=date(2026, 1, 1),
        documents=[],
        approval=ApprovalFacts(doc_id="a", conditions_text=[{"value": "提供原件", "evidence": evidence}]),
    )
    assert run_semantic(facts, ["C-APR-002"])[0].status == FindingStatus.NEEDS_HUMAN
    facts.approval_conditions = [
        ApprovalCondition(
            cond_id="c1",
            text="提供原件",
            category="documents",
            bound_check_id="C-DOC-001",
            evidence=evidence,
            parse_confidence=0.5,
        )
    ]
    assert run_semantic(facts, ["C-APR-002"])[0].status == FindingStatus.NEEDS_HUMAN


def test_missing_seal_does_not_become_pass() -> None:
    facts = CaseFacts(
        case_id="sim",
        review_date=date(2026, 1, 1),
        documents=[],
        loan_contracts=[LoanContractFacts(doc_id="l", version_label="signed", seals=SealFacts())],
    )
    assert all(f.status == FindingStatus.NEEDS_HUMAN for f in run_semantic(facts, ["C-CON-005"]))
    seal = facts.loan_contracts[0].seals.borrower_seal
    seal.value, seal.evidence = False, Evidence(doc_id="l", page=1, text="签章区域为空")
    assert run_semantic(facts, ["C-CON-005"])[0].status == FindingStatus.FAIL
