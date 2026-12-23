"""Local semantic fallback. Configure a model separately before claiming semantic coverage."""

from __future__ import annotations

from collections.abc import Callable

from loanreview.llm.structured import StructuredClient
from loanreview.schemas import CaseFacts, Finding

from . import judges, visual


def run_semantic(
    ctx: CaseFacts,
    check_ids: list[str] | None = None,
    findings: list[Finding] | None = None,
    threshold: float = 0.85,
    client: StructuredClient | None = None,
) -> list[Finding]:
    if not 0 <= threshold <= 1:
        raise ValueError("semantic threshold must be between zero and one")
    checks: dict[str, Callable[[], list[Finding]]] = {
        "C-APR-002": lambda: judges.conditions(ctx, findings or [], threshold),
        "C-USE-001": lambda: judges.purposes(ctx, threshold),
        "C-USE-002": lambda: judges.invoice_items(ctx, threshold),
        "C-USE-005": lambda: judges.business_scope(ctx, threshold),
        "C-CON-005": lambda: visual.check_seals(ctx),
    }
    selected = list(checks) if check_ids is None else check_ids
    unknown = set(selected) - checks.keys()
    if unknown:
        raise ValueError(f"unknown semantic checks: {sorted(unknown)}")
    outcomes = [f for check_id in selected for f in checks[check_id]()]
    if client is not None:
        from .model import resolve

        outcomes = [resolve(ctx, f, client, threshold) for f in outcomes]
    return outcomes


__all__ = ["run_semantic"]
