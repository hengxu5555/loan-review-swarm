"""G2: document availability and validity. No filesystem access in checks."""

from __future__ import annotations

from loanreview.schemas import CaseFacts, CheckKind, CheckSpec, DocType, Finding, FindingStatus, Severity

from .helpers import compare, missing_doc, missing_field, not_applicable, reliable, result
from .registry import register_check


def _spec(n: str, name: str, eligible: bool) -> CheckSpec:
    return CheckSpec(
        check_id=f"C-DOC-{n}",
        name=name,
        group="G2_completeness",
        severity=Severity.MAJOR,
        kind=CheckKind.DETERMINISTIC,
        basis="示例材料清单；通用审核实践",
        policy_eligible=eligible,
        remediable=True,
        owner_role="completeness_reviewer",
    )


C_DOC_001 = _spec("001", "必备材料齐全", True)
C_DOC_002 = _spec("002", "批复要求的附加材料已提供", True)
C_DOC_003 = _spec("003", "材料有效（执照、决议）", False)
BASE = (DocType.CREDIT_APPROVAL, DocType.LOAN_CONTRACT, DocType.DRAWDOWN_APPLICATION)
ENTRUSTED = (DocType.ENTRUSTED_PAYMENT_APPLICATION, DocType.TRADE_CONTRACT, DocType.INVOICE, DocType.PAYEE_LICENSE)


@register_check(C_DOC_001)
def check_required_documents(ctx: CaseFacts) -> list[Finding]:
    required = set(BASE)
    out: list[Finding] = []
    if ctx.drawdown:
        if not reliable(ctx.drawdown.payment_method):
            out.append(missing_field(C_DOC_001, ctx, "支付方式", ctx.drawdown.payment_method, "payment_method"))
        elif ctx.drawdown.payment_method.value == "受托支付":
            required.update(ENTRUSTED)
            if ctx.allow_invoice_deferral:
                required.discard(DocType.INVOICE)
        elif ctx.drawdown.payment_method.value != "自主支付":
            out.append(
                result(
                    C_DOC_001,
                    ctx,
                    FindingStatus.NEEDS_HUMAN,
                    "未知支付方式",
                    "需人工确认适用材料清单。",
                    subject_key="payment_method",
                )
            )
    if ctx.approval:
        if not reliable(ctx.approval.product):
            out.append(missing_field(C_DOC_001, ctx, "贷款品种", ctx.approval.product, "product"))
        elif ctx.approval.product.value != "流动资金贷款":
            out.append(
                result(
                    C_DOC_001,
                    ctx,
                    FindingStatus.NEEDS_HUMAN,
                    "贷款品种清单未配置",
                    "本地示例仅配置流动资金贷款材料清单。",
                    subject_key="product",
                )
            )
        if not reliable(ctx.approval.guarantee_types):
            out.append(missing_field(C_DOC_001, ctx, "担保方式", ctx.approval.guarantee_types, "guarantee_types"))
        else:
            guarantee = str(ctx.approval.guarantee_types.value)
            if "保证" in guarantee:
                required.add(DocType.GUARANTEE_CONTRACT)
            if "抵押" in guarantee:
                required.add(DocType.MORTGAGE_CONTRACT)
    out.extend(
        missing_doc(C_DOC_001, ctx, dt, "材料清单要求提供该类单据。") for dt in sorted(required) if not ctx.has(dt)
    )
    if not out:
        out.append(result(C_DOC_001, ctx, FindingStatus.PASS, "必备材料齐全", "示例清单所列材料均已提供。"))
    return out


@register_check(C_DOC_002)
def check_additional_documents(ctx: CaseFacts) -> list[Finding]:
    conditions = [c for c in ctx.approval_conditions if c.category == "documents"]
    if not conditions:
        return [not_applicable(C_DOC_002, ctx, "未解析出附加材料条件；解析完整性由 C-APR-002 核验。")]
    out: list[Finding] = []
    for c in conditions:
        if c.parse_confidence < 0.85 or not c.required_doc_types:
            out.append(
                result(
                    C_DOC_002,
                    ctx,
                    FindingStatus.NEEDS_HUMAN,
                    "附加材料条件待确认",
                    c.text,
                    evidence=[c.evidence],
                    subject_key=c.cond_id,
                )
            )
            continue
        for dt in c.required_doc_types:
            out.append(
                result(
                    C_DOC_002,
                    ctx,
                    FindingStatus.PASS if ctx.has(dt) else FindingStatus.FAIL,
                    "批复附加材料",
                    c.text,
                    expected=f"应提供：{dt.value}",
                    actual="已提供" if ctx.has(dt) else "未提供",
                    evidence=[c.evidence],
                    subject_key=f"{c.cond_id}:{dt.value}",
                )
            )
    return out


@register_check(C_DOC_003)
def check_document_validity(ctx: CaseFacts) -> list[Finding]:
    out: list[Finding] = []
    license_ = ctx.payee_license
    if license_:
        if license_.valid_to.present:
            out.append(
                compare(
                    C_DOC_003,
                    ctx,
                    f"{license_.doc_id}:validity",
                    "营业执照有效期",
                    [license_.valid_to],
                    license_.valid_to.value is not None and license_.valid_to.value >= ctx.review_date,
                    f"不早于 {ctx.review_date}",
                    str(license_.valid_to.value),
                )
            )
        elif reliable(license_.valid_indefinitely) and license_.valid_indefinitely.value is True:
            out.append(
                compare(
                    C_DOC_003,
                    ctx,
                    f"{license_.doc_id}:validity",
                    "营业执照长期有效",
                    [license_.valid_indefinitely],
                    True,
                    "明确标注长期",
                    "长期",
                )
            )
        else:
            out.append(
                missing_field(
                    C_DOC_003, ctx, "营业执照期限（或长期标识）", license_.valid_to, f"{license_.doc_id}:validity"
                )
            )
    loan = ctx.signed_loan_contract()
    for r in ctx.resolutions:
        out.append(
            compare(
                C_DOC_003,
                ctx,
                f"{r.doc_id}:approval",
                "决议同意借款",
                [r.approves_borrowing],
                r.approves_borrowing.value is True,
                "同意借款",
                str(r.approves_borrowing.value),
            )
        )
        if loan:
            out.append(
                compare(
                    C_DOC_003,
                    ctx,
                    f"{r.doc_id}:date",
                    "决议不晚于合同签署",
                    [r.resolution_date, loan.signed_date],
                    r.resolution_date.value is not None
                    and loan.signed_date.value is not None
                    and r.resolution_date.value <= loan.signed_date.value,
                    str(loan.signed_date.value),
                    str(r.resolution_date.value),
                )
            )
        else:
            out.append(
                result(
                    C_DOC_003,
                    ctx,
                    FindingStatus.NEEDS_HUMAN,
                    "无法核验决议日期",
                    "未能确定签署借款合同。",
                    subject_key=f"{r.doc_id}:date",
                )
            )
    return out or [not_applicable(C_DOC_003, ctx, "无执照或决议可核验，缺件由材料清单检查报告。")]
