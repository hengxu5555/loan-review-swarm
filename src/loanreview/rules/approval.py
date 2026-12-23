"""G1: approval validity and available facility."""

from __future__ import annotations

from loanreview.schemas import CaseFacts, CheckKind, CheckSpec, Finding, FindingStatus, Severity

from .helpers import compare, missing_field, not_applicable, result
from .registry import register_check

C_APR_001 = CheckSpec(
    check_id="C-APR-001",
    name="授信批复在有效期内",
    group="G1_approval",
    severity=Severity.BLOCKER,
    kind=CheckKind.DETERMINISTIC,
    basis="通用审核实践",
    policy_eligible=False,
    remediable=False,
    owner_role="condition_analyst",
)
C_APR_003 = CheckSpec(
    check_id="C-APR-003",
    name="提款金额不超过可用额度",
    group="G1_approval",
    severity=Severity.BLOCKER,
    kind=CheckKind.DETERMINISTIC,
    basis="通用审核实践",
    policy_eligible=False,
    remediable=False,
    owner_role="condition_analyst",
)


@register_check(C_APR_001)
def check_approval_valid(ctx: CaseFacts) -> list[Finding]:
    a = ctx.approval
    if a is None:
        return [not_applicable(C_APR_001, ctx, "未提供批复，由材料齐全检查报告。")]
    d = ctx.drawdown.planned_date if ctx.drawdown else None
    day = d.value if d and d.present else ctx.review_date
    fields = [a.valid_from, a.valid_to]
    if d and d.present:
        fields.append(d)
    ok = (
        a.valid_from.value is not None
        and a.valid_to.value is not None
        and day is not None
        and a.valid_from.value <= day <= a.valid_to.value
    )
    return [
        compare(
            C_APR_001,
            ctx,
            "validity",
            "授信批复有效期",
            fields,
            ok,
            f"{a.valid_from.value} 至 {a.valid_to.value}",
            str(day),
        )
    ]


@register_check(C_APR_003)
def check_available_credit(ctx: CaseFacts) -> list[Finding]:
    a, d, loan = ctx.approval, ctx.drawdown, ctx.signed_loan_contract()
    if a is None or d is None:
        return [not_applicable(C_APR_003, ctx, "缺少批复或提款申请，由材料齐全检查报告。")]
    if loan is None:
        return [
            result(
                C_APR_003,
                ctx,
                FindingStatus.NEEDS_HUMAN,
                "无法确定签署借款合同",
                "须提供唯一且可关联的签署借款合同，不能以审批版代替。",
                subject_key="loan",
            )
        ]
    if a.credit_limit.value is None or a.used_amount.value is None or d.amount.value is None:
        absent = next(f for f in [a.credit_limit, a.used_amount, d.amount] if not f.present)
        return [missing_field(C_APR_003, ctx, "额度或提款金额", absent, "available")]
    available = a.credit_limit.value - a.used_amount.value
    return [
        compare(
            C_APR_003,
            ctx,
            "available",
            "可用授信额度",
            [d.amount, a.credit_limit, a.used_amount],
            d.amount.value <= available and available >= 0,
            str(available),
            str(d.amount.value),
        ),
        compare(
            C_APR_003,
            ctx,
            "contract",
            "借款合同金额",
            [d.amount, loan.amount],
            loan.amount.value is not None and d.amount.value <= loan.amount.value,
            str(loan.amount.value),
            str(d.amount.value),
        ),
    ]
