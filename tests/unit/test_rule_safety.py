"""Regression tests for missing-data passes, wrong joins and independent defects."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from loanreview.rules.approval import check_approval_valid, check_available_credit
from loanreview.rules.completeness import check_document_validity, check_required_documents
from loanreview.rules.contract import check_contract_versions, check_loan_matches_approval
from loanreview.rules.payment import (
    check_entrusted_threshold,
    check_invoice_reuse,
    check_payee_matches_counterparty,
    check_payment_coverage,
)
from loanreview.rules.registry import all_specs, deterministic_checks
from loanreview.schemas import (
    ApprovalFacts,
    CaseFacts,
    DocType,
    DrawdownFacts,
    EntrustedPaymentFacts,
    Evidence,
    Fact,
    FindingStatus,
    InvoiceFacts,
    InvoiceRegistryEntry,
    LoanContractFacts,
    PayeeLicenseFacts,
    TradeContractFacts,
)
from loanreview.semantic import run_semantic


def fact(value: Any, doc: str = "doc") -> Any:
    return {"value": value, "evidence": Evidence(doc_id=doc, page=1, text=str(value))}


def case() -> CaseFacts:
    return CaseFacts(
        case_id="synthetic-1",
        review_date=date(2026, 9, 10),
        documents=[],
        entrusted_payment_threshold=Decimal("500000.00"),
        approval=ApprovalFacts(
            doc_id="a",
            borrower_name=fact("模拟甲方有限公司"),
            borrower_uscc=fact("SIM-001"),
            credit_limit=fact(Decimal("1000000")),
            used_amount=fact(Decimal("0")),
            rate_min=fact(Decimal("3")),
            rate_max=fact(Decimal("5")),
            term_months_max=fact(12),
            product=fact("流动资金贷款"),
            valid_from=fact(date(2026, 1, 1)),
            valid_to=fact(date(2026, 12, 31)),
            guarantee_types=fact("信用"),
        ),
        loan_contracts=[
            LoanContractFacts(
                doc_id="loan",
                version_label="signed",
                contract_no=fact("LOAN-1"),
                borrower_name=fact("模拟甲方有限公司"),
                borrower_uscc=fact("SIM-001"),
                amount=fact(Decimal("800000")),
                rate=fact(Decimal("4")),
                term_months=fact(12),
                product=fact("流动资金贷款"),
                key_clauses={"第一条": fact("按时还款。", "loan")},
            )
        ],
        drawdown=DrawdownFacts(doc_id="d", amount=fact(Decimal("600000")), payment_method=fact("受托支付")),
        entrusted_payment=EntrustedPaymentFacts(
            doc_id="ep",
            amount=fact(Decimal("600000")),
            payee_name=fact("模拟乙方有限公司"),
            trade_contract_no=fact("TRADE-1"),
        ),
        trade_contracts=[
            TradeContractFacts(
                doc_id="tc",
                contract_no=fact("TRADE-1"),
                seller_name=fact("模拟乙方有限公司"),
                amount=fact(Decimal("700000")),
                paid_amount=fact(Decimal("0")),
            )
        ],
        invoices=[
            InvoiceFacts(
                doc_id="inv",
                invoice_no=fact("SIM-INV-1"),
                seller_name=fact("模拟乙方有限公司"),
                trade_contract_no=fact("TRADE-1"),
                total_with_tax=fact(Decimal("650000")),
            )
        ],
    )


def test_catalog_matches_spec() -> None:
    import re
    from pathlib import Path

    text = (Path(__file__).parents[2] / "docs/03-checks.md").read_text()
    expected = set(re.findall(r"^\| (C-[A-Z]+-\d{3}) \|", text, re.M))
    assert set(all_specs()) == expected
    assert len(expected) == 20
    assert callable(run_semantic)


@pytest.mark.parametrize("check", deterministic_checks(), ids=lambda r: r.spec.check_id)
def test_empty_case_never_crashes_or_passes(check: Any) -> None:
    ctx = CaseFacts(case_id="empty", review_date=date(2026, 1, 1), documents=[])
    assert check.fn
    findings = check.fn(ctx)
    assert findings
    assert not any(f.status == FindingStatus.PASS for f in findings)


def test_payee_does_not_pass_without_counterparties() -> None:
    ctx = case()
    ctx.trade_contracts = []
    assert check_payee_matches_counterparty(ctx)[0].status == FindingStatus.NEEDS_HUMAN
    ctx = case()
    ctx.invoices = []
    assert check_payee_matches_counterparty(ctx)[0].status == FindingStatus.NEEDS_HUMAN
    ctx = case()
    ctx.invoices[0].seller_name = Fact[str]()
    assert check_payee_matches_counterparty(ctx)[0].status == FindingStatus.NEEDS_HUMAN


def test_payee_account_difference_and_missing_side() -> None:
    ctx = case()
    ctx.entrusted_payment.payee_account = Fact[str](**fact("123", "ep"))
    out = check_payee_matches_counterparty(ctx)
    assert any(f.status == FindingStatus.NEEDS_HUMAN for f in out)
    ctx.trade_contracts[0].seller_account = Fact[str](**fact("456", "tc"))
    assert any(f.status == FindingStatus.FAIL for f in check_payee_matches_counterparty(ctx))


def test_multiple_contracts_do_not_pool_unrelated_invoices() -> None:
    ctx = case()
    ctx.invoices[0].total_with_tax = Fact[Decimal](**fact(Decimal("100")))
    ctx.trade_contracts.append(TradeContractFacts(doc_id="other", contract_no=fact("OTHER")))
    ctx.invoices.append(
        InvoiceFacts(
            doc_id="other-inv",
            invoice_no=fact("OTHER-I"),
            trade_contract_no=fact("OTHER"),
            total_with_tax=fact(Decimal("9999999")),
        )
    )
    assert any(
        f.status == FindingStatus.FAIL and f.subject_key.endswith(":invoice") for f in check_payment_coverage(ctx)
    )


def test_duplicate_invoices_cannot_inflate_coverage() -> None:
    ctx = case()
    ctx.invoices.append(ctx.invoices[0].model_copy(update={"doc_id": "copy"}))
    assert any(f.status == FindingStatus.NEEDS_HUMAN for f in check_payment_coverage(ctx))
    assert any(f.status == FindingStatus.FAIL for f in check_invoice_reuse(ctx))


def test_invoice_registry_excludes_current_case() -> None:
    ctx = case()
    ctx.invoice_registry = [
        InvoiceRegistryEntry(invoice_no="SIM-INV-1", case_id=ctx.case_id, amount_with_tax=Decimal(1))
    ]
    assert check_invoice_reuse(ctx)[0].status == FindingStatus.PASS
    ctx.invoice_registry[0].case_id = "other-case"
    assert check_invoice_reuse(ctx)[0].status == FindingStatus.FAIL


def test_threshold_is_explicit_and_boundary_is_inclusive() -> None:
    ctx = case()
    ctx.entrusted_payment_threshold = None
    assert check_entrusted_threshold(ctx)[0].status == FindingStatus.NEEDS_HUMAN
    ctx.entrusted_payment_threshold = Decimal("600000")
    ctx.drawdown.payment_method = Fact[str](**fact("自主支付"))
    assert check_entrusted_threshold(ctx)[0].status == FindingStatus.FAIL
    ctx.drawdown.amount = Fact[Decimal](**fact(Decimal("599999.99")))
    assert check_entrusted_threshold(ctx)[0].status == FindingStatus.PASS


def test_review_date_is_used_and_expired_approval_fails() -> None:
    ctx = case()
    assert check_approval_valid(ctx)[0].status == FindingStatus.PASS
    ctx.review_date = date(2027, 1, 1)
    assert check_approval_valid(ctx)[0].status == FindingStatus.FAIL


def test_credit_and_contract_caps_are_independent() -> None:
    ctx = case()
    assert all(f.status == FindingStatus.PASS for f in check_available_credit(ctx))
    ctx.approval.used_amount = Fact[Decimal](**fact(Decimal("500000")))
    ctx.drawdown.amount = Fact[Decimal](**fact(Decimal("900000")))
    out = check_available_credit(ctx)
    assert len(out) == 2 and all(f.status == FindingStatus.FAIL for f in out)
    assert len({f.subject_key for f in out}) == 2


def test_approved_version_cannot_substitute_for_signed() -> None:
    ctx = case()
    ctx.loan_contracts[0].version_label = "approved"
    assert check_available_credit(ctx)[0].status == FindingStatus.NEEDS_HUMAN


def test_multiple_loan_defects_survive_as_unique_subjects() -> None:
    ctx = case()
    ctx.loan_contracts[0].amount = Fact[Decimal](**fact(Decimal("2000000")))
    ctx.loan_contracts[0].rate = Fact[Decimal](**fact(Decimal("9")))
    fails = [f for f in check_loan_matches_approval(ctx) if f.status == FindingStatus.FAIL]
    assert {f.subject_key for f in fails} == {"amount", "rate"}


def test_version_punctuation_is_ignored_but_changed_terms_fail() -> None:
    ctx = case()
    approved = ctx.loan_contracts[0].model_copy(deep=True, update={"doc_id": "approved", "version_label": "approved"})
    ctx.loan_contracts.append(approved)
    ctx.loan_contracts[0].key_clauses["第一条"] = Fact[str](**fact("按时还款.", "loan"))
    assert all(f.status == FindingStatus.PASS for f in check_contract_versions(ctx))
    ctx.loan_contracts[0].rate = Fact[Decimal](**fact(Decimal("7")))
    assert any(f.subject_key == "rate" and f.status == FindingStatus.FAIL for f in check_contract_versions(ctx))


def test_unknown_license_expiry_is_not_permanent() -> None:
    ctx = case()
    ctx.payee_license = PayeeLicenseFacts(doc_id="license")
    assert check_document_validity(ctx)[0].status == FindingStatus.NEEDS_HUMAN
    ctx.payee_license.valid_indefinitely = Fact[bool](**fact(True))
    assert check_document_validity(ctx)[0].status == FindingStatus.PASS


def test_missing_documents_have_expected_material() -> None:
    missing = [f for f in check_required_documents(case()) if f.status == FindingStatus.FAIL]
    assert missing and all(f.expected.startswith("应提供：") for f in missing)
    assert any(DocType.CREDIT_APPROVAL.value in f.expected for f in missing)


def test_requirements_description_matches_runtime_catalog() -> None:
    from pathlib import Path

    import yaml

    from loanreview.rules.completeness import BASE, ENTRUSTED

    document = yaml.safe_load((Path(__file__).parents[2] / "src/loanreview/rules/requirements.yaml").read_text())
    assert document["base"] == [value.value for value in BASE]
    assert document["entrusted"] == [value.value for value in ENTRUSTED]
