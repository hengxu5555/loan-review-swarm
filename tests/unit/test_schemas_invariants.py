from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from loanreview.schemas import (
    BBox,
    CaseFacts,
    Evidence,
    Fact,
    Finding,
    FindingStatus,
    Producer,
    Severity,
    Verdict,
    derive_verdict,
)
from loanreview.schemas.facts import ApprovalFacts, DrawdownFacts, LoanContractFacts


def test_coordinates_require_order_and_one_based_page():
    with pytest.raises(ValidationError):
        BBox(x0=8, y0=0, x1=2, y1=10)
    with pytest.raises(ValidationError):
        Evidence(doc_id="d", page=0, text="text")
    with pytest.raises(ValidationError):
        BBox(x0=0, y0=0, x1=float("inf"), y1=10)


def test_money_is_finite_and_quantized():
    facts = ApprovalFacts(doc_id="d", credit_limit=Fact(value=Decimal("12.345")))
    assert facts.credit_limit.value == Decimal("12.35")
    with pytest.raises(ValidationError):
        ApprovalFacts(doc_id="d", credit_limit={"value": "NaN"})


def test_failure_requires_evidence_or_nonempty_expected():
    with pytest.raises(ValidationError):
        Finding(
            case_id="c",
            check_id="C-DOC-001",
            status=FindingStatus.FAIL,
            severity=Severity.MAJOR,
            title="x",
            message="x",
            expected="",
            producer=Producer(kind="rule", name="r"),
        )


def test_empty_results_never_approve():
    assert derive_verdict([], {}) == Verdict.ESCALATE


def test_blank_fact_not_present():
    assert not Fact(value=" \n").present
    assert Fact(value=Decimal(0)).present


def test_signed_lookup_never_substitutes_approved_or_wrong_number():
    ctx = CaseFacts(
        case_id="c",
        review_date=date(2026, 9, 10),
        documents=[],
        drawdown=DrawdownFacts(doc_id="d", loan_contract_no=Fact(value="B")),
        loan_contracts=[LoanContractFacts(doc_id="d", version_label="signed", contract_no=Fact(value="A"))],
    )
    assert ctx.signed_loan_contract() is None
    ctx.loan_contracts[0].version_label = "approved"
    assert ctx.signed_loan_contract() is None
