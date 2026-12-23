"""C-USE-004 参考测试：每条规则至少覆盖 不适用 / 缺字段 / 通过 / 每种不一致 四类用例。"""

from datetime import date

from loanreview.rules.payment import check_payee_matches_counterparty
from loanreview.schemas import (
    CaseFacts,
    DocType,
    Document,
    EntrustedPaymentFacts,
    Evidence,
    Fact,
    FindingStatus,
    InvoiceFacts,
    TradeContractFacts,
)


def _ev(doc: str, text: str) -> Evidence:
    return Evidence(doc_id=doc, page=1, text=text)


def _doc(doc_id: str, t: DocType) -> Document:
    return Document(doc_id=doc_id, case_id="c1", doc_type=t, file_name=f"{doc_id}.pdf", sha256="0" * 64, pages=1)


def _ctx(payee: str | None, seller: str, inv_seller: str) -> CaseFacts:
    return CaseFacts(
        case_id="c1",
        review_date=date(2026, 9, 10),
        documents=[
            _doc("ep", DocType.ENTRUSTED_PAYMENT_APPLICATION),
            _doc("tc", DocType.TRADE_CONTRACT),
            _doc("inv", DocType.INVOICE),
        ],
        entrusted_payment=EntrustedPaymentFacts(
            doc_id="ep",
            payee_name=Fact[str](value=payee, evidence=_ev("ep", payee or "")),
        ),
        trade_contracts=[
            TradeContractFacts(doc_id="tc", seller_name=Fact[str](value=seller, evidence=_ev("tc", seller))),
        ],
        invoices=[
            InvoiceFacts(
                doc_id="inv",
                invoice_no=Fact[str](value="00000000000000000001"),
                seller_name=Fact[str](value=inv_seller, evidence=_ev("inv", inv_seller)),
            ),
        ],
    )


SELLER = "星河钢材（上海）有限公司"


def test_pass_when_all_match_after_normalization() -> None:
    out = check_payee_matches_counterparty(_ctx("星河钢材(上海)有限公司", SELLER, SELLER))
    assert [f.status for f in out] == [FindingStatus.PASS]


def test_fail_when_invoice_seller_differs() -> None:
    out = check_payee_matches_counterparty(_ctx(SELLER, SELLER, "远帆贸易有限公司"))
    assert len(out) == 1 and out[0].status == FindingStatus.FAIL
    assert {e.doc_id for e in out[0].evidence} == {"ep", "inv"}


def test_needs_human_when_payee_missing() -> None:
    out = check_payee_matches_counterparty(_ctx(None, "A公司", "A公司"))
    assert out[0].status == FindingStatus.NEEDS_HUMAN
