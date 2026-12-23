"""Append policy conclusions; never mutate prior findings."""

from __future__ import annotations

from loanreview.schemas import CaseFacts, CheckSpec, Finding, FindingStatus, Policy, Producer

from .evaluator import evaluate
from .store import validate_activation


def scoped_facts(finding: Finding, ctx: CaseFacts) -> CaseFacts:
    evidence_docs = {e.doc_id for e in finding.evidence}
    scoped = ctx.model_copy(deep=True)
    for key in ("loan_contracts", "trade_contracts", "invoices", "guarantee_contracts", "resolutions"):
        values = getattr(scoped, key)
        relevant = [v for v in values if v.doc_id in evidence_docs or finding.subject_key.startswith(v.doc_id)]
        # No arbitrary sibling may supply the other side of a relaxing match.
        setattr(scoped, key, relevant)
    if finding.check_id in {"C-APR-002", "C-DOC-002"}:
        scoped.approval_conditions = [
            condition
            for condition in scoped.approval_conditions
            if finding.subject_key == condition.cond_id or finding.subject_key.startswith(condition.cond_id + ":")
        ]
    if finding.check_id == "C-USE-002":
        for invoice in scoped.invoices:
            prefix = f"{invoice.doc_id}:item:"
            if finding.subject_key.startswith(prefix):
                try:
                    invoice.items = [invoice.items[int(finding.subject_key[len(prefix) :])]]
                except (ValueError, IndexError):
                    invoice.items = []
            else:
                invoice.items = []
    return scoped


def apply_policies(finding: Finding, ctx: CaseFacts, policies: list[Policy], spec: CheckSpec) -> list[Finding]:
    if finding.status == FindingStatus.NOT_APPLICABLE:
        return [finding]
    matches: list[Policy] = []
    for policy in policies:
        if policy.status != "ACTIVE" or policy.check_id != finding.check_id:
            continue
        if not spec.policy_eligible and policy.effect == FindingStatus.WARN and finding.status != FindingStatus.PASS:
            continue
        try:
            validate_activation(policy, spec)
        except ValueError:
            continue
        facts = scoped_facts(finding, ctx)
        if evaluate(policy.when, facts, require_reliable_facts=policy.effect != FindingStatus.FAIL):
            matches.append(policy)
    if not matches:
        return [finding]
    effects = {p.effect for p in matches}
    refs = sorted(f"{p.policy_id}@{p.version}" for p in matches)
    status = next(iter(effects)) if len(effects) == 1 else FindingStatus.NEEDS_HUMAN
    message = (
        f"依据审核口径 {', '.join(refs)}：{matches[0].rationale}"
        if len(effects) == 1
        else f"口径冲突：{', '.join(refs)}；需人工裁决。"
    )
    # A restrictive rule's existing FAIL cannot be changed into a softer state,
    # even by a conflict between policies accepted for tightening other results.
    if not spec.policy_eligible and finding.status == FindingStatus.FAIL:
        return [finding]
    overlay = Finding(
        case_id=finding.case_id,
        check_id=finding.check_id,
        check_version=finding.check_version,
        status=status,
        severity=finding.severity,
        title=finding.title,
        message=message,
        expected=finding.expected or "符合已批准的审核口径",
        actual=finding.actual,
        evidence=finding.evidence,
        confidence=finding.confidence,
        producer=Producer(kind="policy", name=",".join(refs)),
        policy_refs=refs,
        subject_key=finding.subject_key,
        supersedes=finding.finding_id,
    )
    return [finding, overlay]
