"""Conservative local semantic checks. No model claims are fabricated.

Only exact, evidenced matches or verified rule bindings can pass. All other
semantic judgments remain pending until a configured model or human reviews them.
"""

from __future__ import annotations

from loanreview.rules.helpers import normalize_text, not_applicable, reliable, result
from loanreview.rules.registry import register_spec_only
from loanreview.schemas import CaseFacts, CheckKind, CheckSpec, Finding, FindingStatus, Severity


def _spec(n: str, name: str, group: str = "payment", remediable: bool = False) -> CheckSpec:
    return CheckSpec(
        check_id=n,
        name=name,
        group="G1_approval" if group == "approval" else "G4_payment",
        severity=Severity.MAJOR,
        kind=CheckKind.SEMANTIC,
        basis="通用审核实践；本地保守核验",
        policy_eligible=True,
        remediable=remediable,
        owner_role="condition_analyst" if group == "approval" else "payment_reviewer",
    )


C_APR_002 = _spec("C-APR-002", "批复放款前提条件逐条落实", "approval", True)
C_USE_001 = _spec("C-USE-001", "贷款用途前后一致")
C_USE_002 = _spec("C-USE-002", "发票品名与交易标的、贷款用途匹配", remediable=True)
C_USE_005 = _spec("C-USE-005", "收款方主营业务与采购内容匹配")
for _specification in (C_APR_002, C_USE_001, C_USE_002, C_USE_005):
    register_spec_only(_specification)


def conditions(ctx: CaseFacts, findings: list[Finding], threshold: float) -> list[Finding]:
    conditions_ = [c for c in ctx.approval_conditions if c.category in {"pre_disbursement", "documents", "guarantee"}]
    if not conditions_:
        if ctx.approval and any(f.present for f in ctx.approval.conditions_text):
            return [
                result(
                    C_APR_002,
                    ctx,
                    FindingStatus.NEEDS_HUMAN,
                    "批复条件未完整解析",
                    "存在条件原文但没有完整结构化核验对象，需人工逐条核验。",
                    evidence=[f.evidence for f in ctx.approval.conditions_text],
                    confidence=0,
                )
            ]
        return [not_applicable(C_APR_002, ctx, "无已声明的放款前提条件。")]
    out: list[Finding] = []
    for condition in conditions_:
        bound = [f for f in findings if f.check_id == condition.bound_check_id]
        status = FindingStatus.NEEDS_HUMAN
        message = "该条件缺少已验证的核验绑定，需人工核验。"
        confidence = 0.0
        if condition.parse_confidence >= threshold and bound:
            statuses = {f.status for f in bound}
            if FindingStatus.FAIL in statuses:
                status, message = FindingStatus.FAIL, "绑定检查项发现条件未落实。"
            elif statuses == {FindingStatus.PASS}:
                status, message = FindingStatus.PASS, "绑定检查项已全部通过。"
            confidence = condition.parse_confidence
        out.append(
            result(
                C_APR_002,
                ctx,
                status,
                condition.text[:30],
                message,
                evidence=[condition.evidence, *(e for f in bound for e in f.evidence)],
                subject_key=condition.cond_id,
                confidence=confidence,
            )
        )
    return out


def purposes(ctx: CaseFacts, threshold: float) -> list[Finding]:
    a, loan, d = ctx.approval, ctx.signed_loan_contract(), ctx.drawdown
    if a is None or loan is None or d is None:
        return [
            result(
                C_USE_001,
                ctx,
                FindingStatus.NEEDS_HUMAN,
                "用途核验材料不足",
                "需批复、签署借款合同和提款申请用途。",
                confidence=0,
            )
        ]
    facts = [a.purpose, loan.purpose, d.purpose]
    confidence = min(f.confidence for f in facts)
    exact = (
        all(reliable(f) and f.evidence for f in facts)
        and confidence >= threshold
        and len({normalize_text(str(f.value)) for f in facts}) == 1
    )
    return [
        result(
            C_USE_001,
            ctx,
            FindingStatus.PASS if exact else FindingStatus.NEEDS_HUMAN,
            "贷款用途前后一致" if exact else "贷款用途需语义核验",
            "三处用途原文归一化后完全一致。" if exact else "用途缺失或存在表述差异，尚无充分语义依据，需人工核验。",
            evidence=[f.evidence for f in facts],
            confidence=confidence if exact else 0,
        )
    ]


def invoice_items(ctx: CaseFacts, threshold: float) -> list[Finding]:
    if not ctx.invoices:
        return [not_applicable(C_USE_002, ctx, "无发票可核验，缺件由材料清单检查报告。")]
    loan = ctx.signed_loan_contract()
    out: list[Finding] = []
    for inv in ctx.invoices:
        matches = [
            t
            for t in ctx.trade_contracts
            if inv.trade_contract_no.present and t.contract_no.value == inv.trade_contract_no.value
        ]
        if not inv.trade_contract_no.present and len(ctx.trade_contracts) == 1:
            matches = ctx.trade_contracts
        trade = matches[0] if len(matches) == 1 else None
        if not inv.items:
            out.append(
                result(
                    C_USE_002,
                    ctx,
                    FindingStatus.NEEDS_HUMAN,
                    "发票品名未识别",
                    "须识别发票逐项品名后核验。",
                    subject_key=f"{inv.doc_id}:items",
                    confidence=0,
                )
            )
        for index, item in enumerate(inv.items):
            facts = [item.name]
            if trade:
                facts.append(trade.subject)
            if loan:
                facts.append(loan.purpose)
            confidence = min(f.confidence for f in facts)
            exact = (
                len(facts) == 3
                and all(reliable(f) and f.evidence for f in facts)
                and confidence >= threshold
                and len({normalize_text(str(f.value)) for f in facts}) == 1
            )
            out.append(
                result(
                    C_USE_002,
                    ctx,
                    FindingStatus.PASS if exact else FindingStatus.NEEDS_HUMAN,
                    "发票品名用途核验",
                    "品名、交易标的和贷款用途原文完全一致。"
                    if exact
                    else "品名与交易标的、贷款用途尚无充分匹配依据，需人工语义核验。",
                    evidence=[f.evidence for f in facts],
                    subject_key=f"{inv.doc_id}:item:{index}",
                    confidence=confidence if exact else 0,
                )
            )
    return out


def business_scope(ctx: CaseFacts, threshold: float) -> list[Finding]:
    license_ = ctx.payee_license
    if license_ is None or not ctx.trade_contracts:
        return [
            result(
                C_USE_005,
                ctx,
                FindingStatus.NEEDS_HUMAN,
                "经营范围核验材料不足",
                "需提供收款方执照及交易合同。",
                confidence=0,
            )
        ]
    out: list[Finding] = []
    for trade in ctx.trade_contracts:
        facts = [license_.business_scope, trade.subject]
        confidence = min(f.confidence for f in facts)
        exact = (
            all(reliable(f) and f.evidence for f in facts)
            and confidence >= threshold
            and normalize_text(str(facts[0].value)) == normalize_text(str(facts[1].value))
        )
        out.append(
            result(
                C_USE_005,
                ctx,
                FindingStatus.PASS if exact else FindingStatus.NEEDS_HUMAN,
                "收款方经营范围与交易标的核验",
                "经营范围与交易标的完全一致。" if exact else "经营范围与采购内容尚无充分匹配依据，需人工核验。",
                evidence=[f.evidence for f in facts],
                subject_key=trade.doc_id,
                confidence=confidence if exact else 0,
            )
        )
    return out
