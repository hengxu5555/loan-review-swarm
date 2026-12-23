"""Create narrow, exact-match drafts from an explicit human override."""

from __future__ import annotations

from typing import Any

from loanreview.rules.helpers import reliable
from loanreview.rules.registry import all_specs
from loanreview.schemas import CaseFacts, Fact, Finding, FindingStatus, HumanDecision, Policy, PolicyWhen, Predicate

from .apply import scoped_facts
from .store import validate_activation


def propose_from_decision(decision: HumanDecision, finding: Finding, facts: CaseFacts, policy_id: str) -> Policy | None:
    spec = all_specs().get(finding.check_id)
    if (
        spec is None
        or not spec.policy_eligible
        or decision.action != "OVERRIDE_PASS"
        or not decision.promote_to_policy
        or decision.finding_id != finding.finding_id
        or decision.case_id != facts.case_id
        or finding.case_id != facts.case_id
    ):
        return None
    scoped = scoped_facts(finding, facts)
    loan = scoped.signed_loan_contract()
    fields: list[tuple[str, Fact[Any]]] = []
    if (
        finding.check_id == "C-USE-002"
        and len(scoped.invoices) == 1
        and len(scoped.invoices[0].items) == 1
        and len(scoped.trade_contracts) == 1
        and loan
    ):
        fields = [
            ("invoices[*].items[*].name.value", scoped.invoices[0].items[0].name),
            ("trade_contracts[*].subject.value", scoped.trade_contracts[0].subject),
            ("loan_contracts[*].purpose.value", loan.purpose),
        ]
    elif finding.check_id == "C-USE-005" and scoped.payee_license and len(scoped.trade_contracts) == 1:
        fields = [
            ("payee_license.business_scope.value", scoped.payee_license.business_scope),
            ("trade_contracts[*].subject.value", scoped.trade_contracts[0].subject),
        ]
    elif finding.check_id == "C-USE-001" and scoped.approval and scoped.drawdown and loan:
        fields = [
            ("approval.purpose.value", scoped.approval.purpose),
            ("loan_contracts[*].purpose.value", loan.purpose),
            ("drawdown.purpose.value", scoped.drawdown.purpose),
        ]
    if not fields or not all(reliable(fact) and fact.evidence for _, fact in fields):
        return None
    policy = Policy(
        policy_id=policy_id,
        check_id=finding.check_id,
        title=f"{finding.check_id} 人工裁决精确匹配草案",
        when=PolicyWhen(all=[Predicate(path=path, op="eq", value=fact.value) for path, fact in fields]),
        effect=FindingStatus.PASS,
        rationale=f"依据人工裁决，保留两侧原文范围：{decision.comment}",
        source_decision_ids=[decision.decision_id],
        created_by=decision.reviewer,
    )
    validate_activation(policy, spec)
    return policy
