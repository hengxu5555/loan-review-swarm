"""Bounded, read-only policy replay over durable local review snapshots."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import Any

from sqlmodel import Session, col, select

from loanreview.policy.store import validate_activation
from loanreview.review.engine import evaluate_facts
from loanreview.rules import registry
from loanreview.schemas import CaseFacts, Policy
from loanreview.store.agent_models import AgentCaseRow
from loanreview.store.models import CaseRow, RunRow
from loanreview.store.repository import Repository


def preview_policy(repo: Repository, policy: Policy, *, current_case_id: str, limit: int = 100) -> dict[str, Any]:
    if not 1 <= limit <= 100:
        raise ValueError("口径预览最多回放100个已审核案件")
    validate_activation(policy, registry.all_specs()[policy.check_id])
    proposed = policy.model_copy(update={"status": "ACTIVE", "approved_by": "read-only-preview"})
    snapshots: list[tuple[str, str, str]] = []
    with Session(repo.engine) as session:
        session.connection().exec_driver_sql("BEGIN")
        cases = session.exec(
            select(CaseRow)
            .where(col(CaseRow.status).in_(["drafted", "awaiting_human", "decided"]))
            .order_by(col(CaseRow.created_at).desc(), CaseRow.case_id)
            .limit(limit + 1)
        ).all()
        truncated = len(cases) > limit
        for case in cases[:limit]:
            binding = session.get(AgentCaseRow, case.case_id)
            run = (
                session.get(RunRow, binding.run_id)
                if binding and binding.run_id
                else session.exec(
                    select(RunRow)
                    .where(RunRow.case_id == case.case_id)
                    .order_by(col(RunRow.started_at).desc())
                    .limit(1)
                ).first()
            )
            if run is None or run.status != "completed":
                continue
            snapshots.append((case.case_id, case.facts_json, run.policy_snapshot))
    transitions: Counter[str] = Counter()
    current_changes: list[dict[str, str]] = []
    changed_cases: set[str] = set()
    for case_id, raw_facts, raw_policies in snapshots:
        facts = CaseFacts.model_validate_json(raw_facts)
        frozen = [Policy.model_validate(item) for item in json.loads(raw_policies)]
        before = {
            (finding.check_id, finding.subject_key): finding for finding in evaluate_facts(facts, frozen, client=None)
        }
        candidate = [value for value in frozen if value.policy_id != proposed.policy_id] + [proposed]
        for after in evaluate_facts(facts, candidate, client=None):
            old = before.get((after.check_id, after.subject_key))
            if old is None or after.check_id != policy.check_id or old.status == after.status:
                continue
            changed_cases.add(case_id)
            transitions[f"{old.status.value}->{after.status.value}"] += 1
            if case_id == current_case_id and len(current_changes) < 4:
                current_changes.append(
                    {
                        "check_id": after.check_id,
                        "subject_key": after.subject_key,
                        "before": old.status.value,
                        "after": after.status.value,
                    }
                )
    history_cases = sum(case_id != current_case_id for case_id, _, _ in snapshots)
    return {
        "basis": "已审核案件当前事实＋各自运行冻结口径，本地保守重算；不重演模型/人工裁决",
        "visibility": "其他案件仅返回汇总，不暴露编号、事实、证据或裁决内容",
        "policy_version": policy.version,
        "sample_cases": len(snapshots),
        "history_cases": history_cases,
        "case_limit": limit,
        "truncated": truncated,
        "changed_cases": len(changed_cases),
        "changed_findings": sum(transitions.values()),
        "transitions": dict(transitions),
        "current_case_changes": current_changes,
        "inputs_sha256": hashlib.sha256(json.dumps(snapshots, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
        "warning": "历史样本为0，不能证明后续适用安全" if not history_cases else "已有样本回放不能证明未覆盖情形的安全",
        "read_only": True,
    }
