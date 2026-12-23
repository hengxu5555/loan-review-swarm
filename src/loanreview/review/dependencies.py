"""Field groups consumed by existing pure checks; invalidate only affected results."""

import hashlib
import json
from typing import TYPE_CHECKING, TypedDict

from loanreview.llm.structured import configured
from loanreview.rules import registry
from loanreview.schemas import CaseFacts, Finding

if TYPE_CHECKING:
    from loanreview.store.models import RunRow
    from loanreview.store.repository import Repository


class StampContext(TypedDict):
    policy_snapshot: str
    semantic_threshold: float
    judge_signature: str


def stamp_context(repo: "Repository", run: "RunRow") -> StampContext:
    """Shared execution identity, without retaining API credentials in a stamp."""
    settings = repo.settings
    model = {
        "configured": configured(settings),
        "enabled": settings.llm_enabled,
        "provider": settings.llm_provider,
        "endpoint": settings.llm_api_base,
        "model": settings.llm_model_main,
        "format": settings.llm_response_format,
        "algorithm": "semantic-structured-v1",
    }
    return {
        "policy_snapshot": run.policy_snapshot,
        "semantic_threshold": settings.semantic_pass_threshold,
        "judge_signature": hashlib.sha256(json.dumps(model, sort_keys=True).encode()).hexdigest(),
    }


NEEDS: dict[str, tuple[str, ...]] = {
    "C-APR-001": ("approval", "drawdown", "review_date"),
    "C-APR-002": ("approval", "approval_conditions", "documents"),
    "C-APR-003": ("approval", "drawdown", "loan_contracts"),
    "C-DOC-001": ("documents", "approval", "drawdown", "allow_invoice_deferral"),
    "C-DOC-002": ("documents", "approval_conditions"),
    "C-DOC-003": ("payee_license", "resolutions", "review_date", "loan_contracts", "drawdown"),
    "C-CON-001": ("approval", "loan_contracts", "drawdown", "guarantee_contracts"),
    "C-CON-002": ("approval", "loan_contracts", "drawdown", "guarantee_contracts"),
    "C-CON-003": ("approval", "loan_contracts", "drawdown", "guarantee_contracts"),
    "C-CON-004": ("loan_contracts", "drawdown"),
    "C-CON-005": ("loan_contracts", "guarantee_contracts", "trade_contracts"),
    "C-USE-001": ("approval", "loan_contracts", "drawdown"),
    "C-USE-002": ("invoices", "trade_contracts", "loan_contracts", "drawdown"),
    "C-USE-003": ("drawdown", "entrusted_payment", "trade_contracts", "invoices", "allow_invoice_deferral"),
    "C-USE-004": ("entrusted_payment", "trade_contracts", "invoices", "payee_account"),
    "C-USE-005": ("payee_license", "trade_contracts"),
    "C-USE-006": ("invoices", "invoice_registry"),
    "C-USE-007": ("drawdown", "entrusted_payment", "entrusted_payment_threshold"),
    "C-DATE-001": ("trade_contracts", "invoices", "drawdown"),
    "C-DATE-002": ("approval", "loan_contracts", "drawdown"),
}


def fingerprint(
    facts: CaseFacts,
    check_id: str,
    findings: list[Finding],
    *,
    policy_snapshot: str,
    semantic_threshold: float,
    judge_signature: str = "",
) -> str:
    # Unrelated policies need not discard a previously completed human decision.
    # Hit counters are audit statistics, not a change to the approved policy.
    policies = [
        {key: value for key, value in p.items() if key != "hit_count"}
        for p in json.loads(policy_snapshot)
        if p["check_id"] == check_id
    ]
    dependencies = set(NEEDS[check_id])
    for policy in policies:
        for clause in ("all", "any"):
            dependencies.update(p["path"].split(".", 1)[0].removesuffix("[*]") for p in policy["when"].get(clause, []))
    payload = facts.model_dump(mode="json", include=dependencies)
    spec = registry.all_specs()[check_id]
    payload["execution"] = {
        "engine_revision": 2,
        "rule": spec.model_dump(mode="json"),
        "policies": sorted(policies, key=lambda p: (p["policy_id"], p["version"])),
    }
    if spec.kind.value != "deterministic":
        payload["execution"].update(semantic_threshold=semantic_threshold, judge_signature=judge_signature)
    if check_id == "C-APR-002":
        bound = {c.bound_check_id for c in facts.approval_conditions}
        payload["bindings"] = [
            f.model_dump(mode="json", exclude={"finding_id", "supersedes", "created_at", "annotations"})
            for f in sorted(findings, key=lambda f: (f.check_id, f.subject_key))
            if f.check_id in bound
        ]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
