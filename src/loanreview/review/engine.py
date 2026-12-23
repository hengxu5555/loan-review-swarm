"""Shared deterministic engine for pipeline, evaluation and MCP."""

from collections.abc import Iterable

from loanreview.llm.structured import StructuredClient
from loanreview.schemas import CaseFacts, CheckKind, Finding, Policy


def evaluate_facts(
    facts: CaseFacts,
    policies: Iterable[Policy] = (),
    *,
    include_history: bool = False,
    client: StructuredClient | None = None,
    threshold: float = 0.85,
) -> list[Finding]:
    from loanreview.policy.apply import apply_policies
    from loanreview.rules import registry
    from loanreview.semantic import run_semantic

    findings: list[Finding] = []
    for cid, spec in sorted(registry.all_specs().items()):
        if spec.kind == CheckKind.DETERMINISTIC:
            check = registry.get(cid).fn
            if check is None:
                raise ValueError(f"检查项未实现：{cid}")
            findings.extend(check(facts))
    findings.extend(run_semantic(facts, findings=findings, threshold=threshold, client=client))
    specs = registry.all_specs()
    active = list(policies)
    chains = [apply_policies(finding, facts, active, specs[finding.check_id]) for finding in findings]
    return [item for chain in chains for item in chain] if include_history else [chain[-1] for chain in chains]
