"""G5 date order checks against the case review date."""

from __future__ import annotations

from itertools import pairwise

from loanreview.schemas import CaseFacts, CheckKind, CheckSpec, Finding, FindingStatus, Severity

from .helpers import compare, not_applicable, result
from .registry import register_check

C_DATE_001 = CheckSpec(
    check_id="C-DATE-001",
    name="交易合同与发票日期逻辑",
    group="G5_dates",
    severity=Severity.MAJOR,
    kind=CheckKind.DETERMINISTIC,
    basis="通用审核实践",
    policy_eligible=True,
    remediable=True,
    owner_role="payment_reviewer",
)
C_DATE_002 = CheckSpec(
    check_id="C-DATE-002",
    name="合同签署与提款日期逻辑",
    group="G5_dates",
    severity=Severity.MAJOR,
    kind=CheckKind.DETERMINISTIC,
    basis="通用审核实践",
    policy_eligible=False,
    remediable=False,
    owner_role="contract_reviewer",
)


@register_check(C_DATE_001)
def check_invoice_dates(ctx: CaseFacts) -> list[Finding]:
    if not ctx.invoices:
        return [not_applicable(C_DATE_001, ctx, "无发票，缺件由材料齐全检查报告。")]
    out: list[Finding] = []
    for invoice in ctx.invoices:
        matches = [
            t
            for t in ctx.trade_contracts
            if invoice.trade_contract_no.present and t.contract_no.value == invoice.trade_contract_no.value
        ]
        if not invoice.trade_contract_no.present and len(ctx.trade_contracts) == 1:
            matches = ctx.trade_contracts
        if len(matches) != 1:
            out.append(
                result(
                    C_DATE_001,
                    ctx,
                    FindingStatus.NEEDS_HUMAN,
                    "发票对应交易合同不明确",
                    "须明确发票与交易合同关联。",
                    subject_key=invoice.doc_id,
                )
            )
            continue
        trade = matches[0]
        out.append(
            compare(
                C_DATE_001,
                ctx,
                invoice.doc_id,
                "发票日期不早于交易合同",
                [invoice.invoice_date, trade.signed_date],
                invoice.invoice_date.value is not None
                and trade.signed_date.value is not None
                and invoice.invoice_date.value >= trade.signed_date.value,
                str(trade.signed_date.value),
                str(invoice.invoice_date.value),
            )
        )
    return out


@register_check(C_DATE_002)
def check_drawdown_dates(ctx: CaseFacts) -> list[Finding]:
    a, d, loan = ctx.approval, ctx.drawdown, ctx.signed_loan_contract()
    if a is None or d is None or loan is None:
        return [
            result(
                C_DATE_002,
                ctx,
                FindingStatus.NEEDS_HUMAN,
                "日期链不完整",
                "须提供批复、提款申请及可确定的签署借款合同。",
            )
        ]
    fields = [
        ("approved", a.approved_date),
        ("signed", loan.signed_date),
        ("applied", d.application_date),
        ("planned", d.planned_date),
        ("end", loan.drawdown_period_end),
    ]
    return [
        compare(
            C_DATE_002,
            ctx,
            f"{name_a}:{name_b}",
            f"日期顺序：{name_a} ≤ {name_b}",
            [left, right],
            left.value is not None and right.value is not None and left.value <= right.value,
            f"不晚于 {right.value}",
            str(left.value),
        )
        for (name_a, left), (name_b, right) in pairwise(fields)
    ]
