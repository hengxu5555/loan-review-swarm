"""G3: deterministic contract and borrower comparisons."""

from __future__ import annotations

import re
from typing import Any

from loanreview.schemas import CaseFacts, CheckKind, CheckSpec, Fact, Finding, FindingStatus, Severity

from .helpers import compare, normalize_org_name, normalize_text, not_applicable, result, split_names
from .registry import register_check


def _spec(n: str, name: str, blocker: bool = False) -> CheckSpec:
    return CheckSpec(
        check_id=f"C-CON-{n}",
        name=name,
        group="G3_contract",
        severity=Severity.BLOCKER if blocker else Severity.MAJOR,
        kind=CheckKind.DETERMINISTIC,
        basis="通用审核实践",
        policy_eligible=False,
        remediable=not blocker,
        owner_role="contract_reviewer",
    )


C_CON_001 = _spec("001", "借款合同要素与批复一致", True)
C_CON_002 = _spec("002", "担保合同与批复、主合同一致")
C_CON_003 = _spec("003", "主体名称与证件号跨单据一致")
C_CON_004 = _spec("004", "签署版与审批版关键条款一致", True)


def _missing_loan(spec: CheckSpec, ctx: CaseFacts) -> list[Finding]:
    return [
        result(
            spec,
            ctx,
            FindingStatus.NEEDS_HUMAN,
            "无法确定签署借款合同",
            "须提供唯一且可关联的签署借款合同。",
            subject_key="signed_loan",
        )
    ]


def _equal(
    spec: CheckSpec, ctx: CaseFacts, key: str, label: str, a: Fact[Any], b: Fact[Any], org: bool = False
) -> Finding:
    norm = normalize_org_name if org else normalize_text
    return compare(spec, ctx, key, label, [a, b], norm(str(a.value)) == norm(str(b.value)), str(a.value), str(b.value))


@register_check(C_CON_001)
def check_loan_matches_approval(ctx: CaseFacts) -> list[Finding]:
    a, loan = ctx.approval, ctx.signed_loan_contract()
    if a is None:
        return [not_applicable(C_CON_001, ctx, "缺少授信批复，由材料齐全检查报告。")]
    if loan is None:
        return _missing_loan(C_CON_001, ctx)
    out = [
        _equal(C_CON_001, ctx, "borrower_name", "借款人名称", a.borrower_name, loan.borrower_name, True),
        _equal(C_CON_001, ctx, "borrower_uscc", "借款人信用代码", a.borrower_uscc, loan.borrower_uscc),
        _equal(C_CON_001, ctx, "product", "贷款品种", a.product, loan.product),
        compare(
            C_CON_001,
            ctx,
            "amount",
            "合同金额不超过授信额度",
            [a.credit_limit, loan.amount],
            a.credit_limit.value is not None
            and loan.amount.value is not None
            and loan.amount.value <= a.credit_limit.value,
            str(a.credit_limit.value),
            str(loan.amount.value),
        ),
        compare(
            C_CON_001,
            ctx,
            "rate",
            "合同利率位于批复区间",
            [a.rate_min, a.rate_max, loan.rate],
            a.rate_min.value is not None
            and a.rate_max.value is not None
            and loan.rate.value is not None
            and a.rate_min.value <= loan.rate.value <= a.rate_max.value,
            f"{a.rate_min.value} 至 {a.rate_max.value}",
            str(loan.rate.value),
        ),
        compare(
            C_CON_001,
            ctx,
            "term_months",
            "合同期限不超过批复上限",
            [a.term_months_max, loan.term_months],
            a.term_months_max.value is not None
            and loan.term_months.value is not None
            and loan.term_months.value <= a.term_months_max.value,
            str(a.term_months_max.value),
            str(loan.term_months.value),
        ),
    ]
    return out


@register_check(C_CON_002)
def check_guarantee_contracts(ctx: CaseFacts) -> list[Finding]:
    a, loan = ctx.approval, ctx.signed_loan_contract()
    if a is None:
        return [not_applicable(C_CON_002, ctx, "无批复，由材料齐全检查报告。")]
    names = split_names(a.guarantor_names.value)
    if not ctx.guarantee_contracts and not names:
        return [not_applicable(C_CON_002, ctx, "无待核验的担保人或担保合同。")]
    if loan is None:
        return _missing_loan(C_CON_002, ctx)
    out: list[Finding] = []
    for g in ctx.guarantee_contracts:
        out.extend(
            [
                _equal(
                    C_CON_002,
                    ctx,
                    f"{g.doc_id}:principal_no",
                    "担保主合同编号",
                    loan.contract_no,
                    g.principal_contract_no,
                ),
                compare(
                    C_CON_002,
                    ctx,
                    f"{g.doc_id}:amount",
                    "担保金额覆盖主债权",
                    [g.principal_amount, loan.amount],
                    g.principal_amount.value is not None
                    and loan.amount.value is not None
                    and g.principal_amount.value >= loan.amount.value,
                    str(loan.amount.value),
                    str(g.principal_amount.value),
                ),
                compare(
                    C_CON_002,
                    ctx,
                    f"{g.doc_id}:guarantor",
                    "担保人在批复清单中",
                    [a.guarantor_names, g.guarantor_name],
                    normalize_org_name(str(g.guarantor_name.value)) in names,
                    str(a.guarantor_names.value),
                    str(g.guarantor_name.value),
                ),
                compare(
                    C_CON_002,
                    ctx,
                    f"{g.doc_id}:type",
                    "担保方式与批复一致",
                    [a.guarantee_types, g.guarantee_type],
                    any(t in str(g.guarantee_type.value) for t in split_names(a.guarantee_types.value)),
                    str(a.guarantee_types.value),
                    str(g.guarantee_type.value),
                ),
            ]
        )
    for name in names:
        if not any(normalize_org_name(str(g.guarantor_name.value)) == name for g in ctx.guarantee_contracts):
            out.append(
                result(
                    C_CON_002,
                    ctx,
                    FindingStatus.FAIL,
                    "缺少对应担保合同",
                    f"担保人 {name} 未提供对应合同。",
                    expected=f"应提供担保合同：{name}",
                    actual="未提供",
                    evidence=[a.guarantor_names.evidence],
                    subject_key=f"guarantor:{name}",
                )
            )
    return out


@register_check(C_CON_003)
def check_borrower_identity(ctx: CaseFacts) -> list[Finding]:
    subjects: list[tuple[str, Fact[str], Fact[str]]] = []
    if ctx.approval:
        subjects.append((ctx.approval.doc_id, ctx.approval.borrower_name, ctx.approval.borrower_uscc))
    subjects.extend((c.doc_id, c.borrower_name, c.borrower_uscc) for c in ctx.loan_contracts)
    if ctx.drawdown:
        subjects.append((ctx.drawdown.doc_id, ctx.drawdown.borrower_name, ctx.drawdown.borrower_uscc))
    subjects.extend((c.doc_id, c.borrower_name, c.borrower_uscc) for c in ctx.guarantee_contracts)
    if len(subjects) < 2:
        return [not_applicable(C_CON_003, ctx, "不足两份可交叉核验的主体材料，缺件由材料清单检查报告。")]
    out: list[Finding] = []
    for index, (doc_a, name_a, uscc_a) in enumerate(subjects):
        for doc_b, name_b, uscc_b in subjects[index + 1 :]:
            out.append(_equal(C_CON_003, ctx, f"{doc_a}:{doc_b}:name", "跨单据借款人名称", name_a, name_b, True))
            out.append(_equal(C_CON_003, ctx, f"{doc_a}:{doc_b}:uscc", "跨单据信用代码", uscc_a, uscc_b))
    return out


def normalize_clause(text: str) -> str:
    return re.sub(r"[\s，,。．.;；:：!！?？、]", "", normalize_text(text))


@register_check(C_CON_004)
def check_contract_versions(ctx: CaseFacts) -> list[Finding]:
    approved = [c for c in ctx.loan_contracts if c.version_label == "approved"]
    signed = ctx.signed_loan_contract()
    if not approved or not any(c.version_label == "signed" for c in ctx.loan_contracts):
        return [not_applicable(C_CON_004, ctx, "未同时提供审批版与签署版借款合同。")]
    if signed is None:
        return _missing_loan(C_CON_004, ctx)
    matching = [c for c in approved if c.contract_no.present and c.contract_no.value == signed.contract_no.value]
    if len(matching) != 1:
        return [
            result(
                C_CON_004,
                ctx,
                FindingStatus.NEEDS_HUMAN,
                "合同版本关联不明确",
                "审批版必须与签署版合同编号唯一对应。",
                subject_key="versions",
            )
        ]
    original = matching[0]
    out: list[Finding] = []
    for key in ("amount", "rate", "term_months"):
        a, b = getattr(original, key), getattr(signed, key)
        out.append(
            compare(C_CON_004, ctx, key, f"版本一致性：{key}", [a, b], a.value == b.value, str(a.value), str(b.value))
        )
    for key in sorted(original.key_clauses.keys() | signed.key_clauses.keys()):
        a, b = original.key_clauses.get(key), signed.key_clauses.get(key)
        if a is None or b is None:
            known = a or b
            out.append(
                result(
                    C_CON_004,
                    ctx,
                    FindingStatus.NEEDS_HUMAN,
                    f"条款抽取不完整：{key}",
                    "一份合同中未识别到该条款，需核对原件确认删改或抽取遗漏。",
                    evidence=[known.evidence] if known else [],
                    subject_key=f"clause:{key}",
                )
            )
        else:
            out.append(
                compare(
                    C_CON_004,
                    ctx,
                    f"clause:{key}",
                    f"关键条款：{key}",
                    [a, b],
                    normalize_clause(str(a.value)) == normalize_clause(str(b.value)),
                    str(a.value),
                    str(b.value),
                )
            )
    if not original.key_clauses or not signed.key_clauses:
        out.append(
            result(
                C_CON_004,
                ctx,
                FindingStatus.NEEDS_HUMAN,
                "关键条款未抽取",
                "需补充关键条款后完成签署版核验。",
                subject_key="clauses",
            )
        )
    return out
