"""Seal conclusions consume extraction results; they do not invent vision output."""

from loanreview.rules.helpers import not_applicable, result
from loanreview.rules.registry import register_spec_only
from loanreview.schemas import (
    CaseFacts,
    CheckKind,
    CheckSpec,
    Finding,
    FindingStatus,
    GuaranteeContractFacts,
    LoanContractFacts,
    Severity,
    TradeContractFacts,
)

C_CON_005 = CheckSpec(
    check_id="C-CON-005",
    name="签章完整",
    group="G3_contract",
    severity=Severity.MAJOR,
    kind=CheckKind.VISUAL,
    basis="通用审核实践",
    policy_eligible=False,
    remediable=True,
    owner_role="contract_reviewer",
)
register_spec_only(C_CON_005)


def check_seals(ctx: CaseFacts) -> list[Finding]:
    contracts: list[LoanContractFacts | GuaranteeContractFacts | TradeContractFacts] = [
        *ctx.loan_contracts,
        *ctx.guarantee_contracts,
        *ctx.trade_contracts,
    ]
    out: list[Finding] = []
    for contract in contracts:
        if getattr(contract, "version_label", "signed") == "approved":
            continue
        category = (
            "借款合同"
            if isinstance(contract, LoanContractFacts)
            else ("担保合同" if isinstance(contract, GuaranteeContractFacts) else "交易合同")
        )
        labels = {"borrower_seal": "借款人章", "legal_rep_signature": "法定代表人签字", "counterparty_seal": "对方章"}
        for key, label in labels.items():
            fact = getattr(contract.seals, key)
            status = FindingStatus.NEEDS_HUMAN
            if fact.present and fact.confidence >= 0.8 and fact.evidence:
                status = FindingStatus.PASS if fact.value else FindingStatus.FAIL
            out.append(
                result(
                    C_CON_005,
                    ctx,
                    status,
                    f"{category}：{label}",
                    f"须人工核对{category}的{label}；尚无可信的图像可见性证据。"
                    if status == FindingStatus.NEEDS_HUMAN
                    else "依据页面图像核验指定签章区域是否可见；不证明印章、签名真实性或法律效力。",
                    expected="必需签章齐全",
                    actual=str(fact.value),
                    evidence=[fact.evidence],
                    subject_key=f"{contract.doc_id}:{key}",
                    confidence=fact.confidence if fact.present else 0,
                )
            )
    return out or [not_applicable(C_CON_005, ctx, "无签署合同可核验。")]
