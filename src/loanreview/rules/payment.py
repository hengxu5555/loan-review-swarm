"""G4 deterministic payment checks, without I/O or model calls."""

from __future__ import annotations

from decimal import Decimal

from loanreview.schemas import CaseFacts, CheckKind, CheckSpec, Finding, FindingStatus, Severity, TradeContractFacts

from .helpers import compare, missing_field, normalize_account, normalize_org_name, not_applicable, reliable, result
from .registry import register_check


def _spec(n: str, name: str, blocker: bool = False) -> CheckSpec:
    return CheckSpec(
        check_id=f"C-USE-{n}",
        name=name,
        group="G4_payment",
        severity=Severity.BLOCKER if blocker else Severity.MAJOR,
        kind=CheckKind.DETERMINISTIC,
        basis="《流动资金贷款管理办法》相关要求（条款号待核对）；通用审核实践",
        policy_eligible=False,
        remediable=not blocker,
        owner_role="payment_reviewer",
    )


C_USE_003 = _spec("003", "支付金额被交易合同与发票覆盖")
C_USE_004 = _spec("004", "收款人与交易对手一致", True)
C_USE_006 = _spec("006", "发票未在其他放款中使用", True)
C_USE_007 = _spec("007", "达到门槛的提款采用受托支付")


def payment_trade(ctx: CaseFacts) -> TradeContractFacts | None:
    if ctx.entrusted_payment and ctx.entrusted_payment.trade_contract_no.present:
        matches = [
            t for t in ctx.trade_contracts if t.contract_no.value == ctx.entrusted_payment.trade_contract_no.value
        ]
        return matches[0] if len(matches) == 1 else None
    return ctx.trade_contracts[0] if len(ctx.trade_contracts) == 1 else None


@register_check(C_USE_003)
def check_payment_coverage(ctx: CaseFacts) -> list[Finding]:
    ep = ctx.entrusted_payment
    if ep is None:
        return [not_applicable(C_USE_003, ctx, "无受托支付申请。")]
    tc = payment_trade(ctx)
    if tc is None:
        return [
            result(
                C_USE_003,
                ctx,
                FindingStatus.NEEDS_HUMAN,
                "无法确定支付对应交易合同",
                "交易合同缺失或关联不唯一，不能汇总其他交易的合同、发票金额。",
                subject_key="trade",
            )
        ]
    out = [
        compare(
            C_USE_003,
            ctx,
            f"{tc.doc_id}:contract",
            "交易合同未付款额覆盖支付",
            [ep.amount, tc.amount, tc.paid_amount],
            ep.amount.value is not None
            and tc.amount.value is not None
            and tc.paid_amount.value is not None
            and ep.amount.value <= tc.amount.value - tc.paid_amount.value,
            f"合同 {tc.amount.value} 减已付 {tc.paid_amount.value}",
            str(ep.amount.value),
        )
    ]
    invoices = [
        i for i in ctx.invoices if i.trade_contract_no.value == tc.contract_no.value and i.trade_contract_no.present
    ]
    if len(ctx.trade_contracts) == 1:
        invoices.extend(i for i in ctx.invoices if not i.trade_contract_no.present)
    if not invoices:
        out.append(
            result(
                C_USE_003,
                ctx,
                FindingStatus.WARN if ctx.allow_invoice_deferral else FindingStatus.FAIL,
                "缺少对应交易发票",
                "已配置允许发票后补。" if ctx.allow_invoice_deferral else "应提供对应交易合同项下的发票。",
                expected="应提供：invoice",
                actual="未提供可关联发票",
                subject_key=f"{tc.doc_id}:invoice",
            )
        )
    elif len({i.invoice_no.value for i in invoices if i.invoice_no.present}) != len(invoices):
        out.append(
            result(
                C_USE_003,
                ctx,
                FindingStatus.NEEDS_HUMAN,
                "发票号码缺失或重复",
                "发票号码须唯一且完整后才能汇总金额。",
                subject_key=f"{tc.doc_id}:invoice",
            )
        )
    else:
        total = sum((i.total_with_tax.value or Decimal(0) for i in invoices), Decimal(0))
        out.append(
            compare(
                C_USE_003,
                ctx,
                f"{tc.doc_id}:invoice",
                "发票金额覆盖支付",
                [ep.amount, *(i.total_with_tax for i in invoices)],
                ep.amount.value is not None and ep.amount.value <= total,
                str(total),
                str(ep.amount.value),
            )
        )
    return out


@register_check(C_USE_004)
def check_payee_matches_counterparty(ctx: CaseFacts) -> list[Finding]:
    ep = ctx.entrusted_payment
    if ep is None:
        return [not_applicable(C_USE_004, ctx, "无受托支付申请；是否必须受托支付由 C-USE-007 判断。")]
    if not reliable(ep.payee_name):
        return [missing_field(C_USE_004, ctx, "受托支付收款人名称", ep.payee_name)]
    tc = payment_trade(ctx)
    if tc is None:
        return [
            result(
                C_USE_004,
                ctx,
                FindingStatus.NEEDS_HUMAN,
                "交易对手无法核对",
                "交易合同缺失或支付对应交易合同不唯一。",
                subject_key="trade",
            )
        ]
    payee = normalize_org_name(str(ep.payee_name.value))
    checked: list[Finding] = [
        compare(
            C_USE_004,
            ctx,
            f"{tc.doc_id}:seller",
            "收款人与交易合同卖方一致",
            [ep.payee_name, tc.seller_name],
            normalize_org_name(str(tc.seller_name.value)) == payee,
            str(tc.seller_name.value),
            str(ep.payee_name.value),
        )
    ]
    if ep.payee_account.present or tc.seller_account.present:
        checked.append(
            compare(
                C_USE_004,
                ctx,
                f"{tc.doc_id}:account",
                "收款账号与合同约定一致",
                [ep.payee_account, tc.seller_account],
                normalize_account(str(ep.payee_account.value)) == normalize_account(str(tc.seller_account.value)),
                str(tc.seller_account.value),
                str(ep.payee_account.value),
            )
        )
    invoices = [
        i for i in ctx.invoices if i.trade_contract_no.value == tc.contract_no.value and i.trade_contract_no.present
    ]
    if len(ctx.trade_contracts) == 1:
        invoices.extend(i for i in ctx.invoices if not i.trade_contract_no.present)
    if not invoices:
        checked.append(
            result(
                C_USE_004,
                ctx,
                FindingStatus.NEEDS_HUMAN,
                "发票销售方无法核对",
                "未提供可关联发票，不能认定收款人与发票销售方一致。",
                subject_key="invoices",
            )
        )
    for inv in invoices:
        checked.append(
            compare(
                C_USE_004,
                ctx,
                f"{inv.doc_id}:seller",
                "收款人与发票销售方一致",
                [ep.payee_name, inv.seller_name],
                normalize_org_name(str(inv.seller_name.value)) == payee,
                str(ep.payee_name.value),
                str(inv.seller_name.value),
            )
        )
    if ctx.payee_account:
        account = ctx.payee_account
        checked.extend(
            [
                compare(
                    C_USE_004,
                    ctx,
                    f"{account.doc_id}:name",
                    "收款账户户名一致",
                    [ep.payee_name, account.name],
                    normalize_org_name(str(account.name.value)) == payee,
                    str(ep.payee_name.value),
                    str(account.name.value),
                ),
                compare(
                    C_USE_004,
                    ctx,
                    f"{account.doc_id}:account",
                    "收款账户账号一致",
                    [ep.payee_account, account.account],
                    normalize_account(str(ep.payee_account.value)) == normalize_account(str(account.account.value)),
                    str(ep.payee_account.value),
                    str(account.account.value),
                ),
            ]
        )
    problems = [f for f in checked if f.status != FindingStatus.PASS]
    if problems:
        return problems
    return [
        result(
            C_USE_004,
            ctx,
            FindingStatus.PASS,
            "收款人与交易对手一致",
            "可关联交易合同和发票的收款主体一致。",
            evidence=[e for f in checked for e in f.evidence],
        )
    ]


@register_check(C_USE_006)
def check_invoice_reuse(ctx: CaseFacts) -> list[Finding]:
    if not ctx.invoices:
        return [not_applicable(C_USE_006, ctx, "无发票可核验，缺件由材料清单检查报告。")]
    out: list[Finding] = []
    seen: set[str] = set()
    for inv in ctx.invoices:
        if not reliable(inv.invoice_no):
            out.append(missing_field(C_USE_006, ctx, "发票号码", inv.invoice_no, inv.doc_id))
            continue
        no = str(inv.invoice_no.value)
        matches = [r.case_id for r in ctx.invoice_registry if r.invoice_no == no and r.case_id != ctx.case_id]
        if no in seen:
            matches.append("本案件重复提交")
        seen.add(no)
        out.append(
            compare(
                C_USE_006,
                ctx,
                inv.doc_id,
                "发票未重复使用",
                [inv.invoice_no],
                not matches,
                "未在其他放款使用且本案唯一",
                ",".join(matches) if matches else "未发现重复",
            )
        )
    return out


@register_check(C_USE_007)
def check_entrusted_threshold(ctx: CaseFacts) -> list[Finding]:
    d = ctx.drawdown
    if d is None:
        return [not_applicable(C_USE_007, ctx, "无提款申请，由材料齐全检查报告。")]
    if ctx.entrusted_payment_threshold is None:
        return [
            result(
                C_USE_007,
                ctx,
                FindingStatus.NEEDS_HUMAN,
                "未配置受托支付门槛",
                "须明确示例银行金额门槛，系统不会自动假定。",
                subject_key="threshold",
            )
        ]
    return [
        compare(
            C_USE_007,
            ctx,
            "payment_method",
            "提款支付方式符合金额门槛",
            [d.amount, d.payment_method],
            d.amount.value is not None
            and (d.amount.value < ctx.entrusted_payment_threshold or d.payment_method.value == "受托支付"),
            f"达到 {ctx.entrusted_payment_threshold} 元应受托支付",
            f"{d.amount.value} 元，{d.payment_method.value}",
        )
    ]
