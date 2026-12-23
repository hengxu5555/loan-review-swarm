"""Grounded-agent checks with dependency idempotence and append-only corrections."""

from __future__ import annotations

import json

from sqlmodel import Session, select

from loanreview.llm.structured import StructuredClient, Usage, configured
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.envelope import AgentToolError
from loanreview.policy.apply import apply_policies
from loanreview.review.dependencies import fingerprint, stamp_context
from loanreview.rules import registry
from loanreview.schemas import CaseFacts, CheckKind, Finding, FindingStatus, Policy, Producer, Severity
from loanreview.semantic import run_semantic
from loanreview.store.agent_models import AgentCaseRow, AgentCheckStampRow
from loanreview.store.db import transaction
from loanreview.store.finding_repo import append_finding, current_findings
from loanreview.store.models import PolicyHitRow, RunRow
from loanreview.store.repository import Conflict, Repository


def run_checks(
    repo: Repository,
    principal: AgentPrincipal,
    facts: CaseFacts,
    check_ids: list[str],
    policies: list[Policy],
    *,
    semantic: bool,
) -> list[Finding]:
    if len(check_ids) != len(set(check_ids)):
        raise ValueError("检查项不能重复")
    for cid in check_ids:
        spec = registry.all_specs()[cid]
        if spec.owner_role != principal.actor:
            raise PermissionError("检查不属于此角色")
        if (spec.kind == CheckKind.DETERMINISTIC) == semantic:
            raise ValueError("检查类型与工具不一致")
    with Session(repo.engine) as session:
        run = session.get(RunRow, principal.run_id)
        binding = session.get(AgentCaseRow, principal.case_id)
        if (
            run is None
            or run.mode != "agents"
            or run.case_id != principal.case_id
            or run.status not in {"running", "completed"}
            or binding is None
            or binding.run_id != run.run_id
        ):
            raise Conflict("检查不属于有效运行")
        context = stamp_context(repo, run)
        frozen_policies = [Policy.model_validate(item) for item in json.loads(run.policy_snapshot)]
        if policies != frozen_policies:
            raise Conflict("检查口径与运行冻结快照不一致")
        current = current_findings(session, principal.case_id)
        stamps = {
            s.check_id: s.facts_hash
            for s in session.exec(
                select(AgentCheckStampRow).where(AgentCheckStampRow.case_id == principal.case_id)
            ).all()
        }
    changed = [cid for cid in check_ids if stamps.get(cid) != fingerprint(facts, cid, current, **context)]
    if not changed:
        return [f for f in current if f.check_id in check_ids]

    client = None
    if semantic and configured(repo.settings):
        with Session(repo.engine) as session:
            run = session.get(RunRow, principal.run_id)
            if run is None or run.tokens_in + run.tokens_out >= repo.settings.swarm_token_budget:
                raise AgentToolError("E_LIMIT", "模型预算已耗尽", "请转交人工核验，不再调用模型。")

        def usage_sink(usage: Usage) -> None:
            unverifiable = not usage.verified or (
                not usage.cached and usage.attempts > 0 and usage.input_tokens + usage.output_tokens <= 0
            )
            try:
                # In-flight usage always belongs to the captured run, even if
                # a newer run has since become the case's active binding.
                repo.record_swarm_usage(principal.run_id, usage.input_tokens, usage.output_tokens)
            finally:
                if unverifiable:
                    with transaction(repo.engine) as session:
                        original_run = session.get(RunRow, principal.run_id)
                        if original_run is not None:
                            original_run.status = "failed"
                            original_run.error = "语义判定器未返回可信模型用量，停止本次运行"
                            session.add(original_run)
                    raise AgentToolError(
                        "E_STATE", "语义判定器用量不可核实，已停止原运行", "请核对模型服务用量后重新发起运行。"
                    )

        client = StructuredClient(repo.settings, usage_sink=usage_sink)
    outcomes: list[Finding] = []
    if semantic:
        outcomes = run_semantic(facts, changed, current, repo.settings.semantic_pass_threshold, client=client)
        if "C-APR-002" in changed and facts.approval is not None and not facts.approval_conditions:
            outcomes = [finding for finding in outcomes if finding.check_id != "C-APR-002"]
            spec = registry.all_specs()["C-APR-002"]
            outcomes.append(
                Finding(
                    case_id=facts.case_id,
                    check_id=spec.check_id,
                    check_version=spec.version,
                    subject_key="empty-condition-review",
                    status=FindingStatus.NEEDS_HUMAN,
                    severity=spec.severity,
                    title="批复条件尚未独立核验",
                    message="空清单需审核员通读批复确认；候选检索无命中不证明不存在放款条件。",
                    evidence=[
                        evidence
                        for evidence in (facts.approval.approval_no.evidence, facts.approval.valid_to.evidence)
                        if evidence is not None
                    ],
                    producer=Producer(kind="rule", name="agent-empty-condition-guard", version="2"),
                )
            )
    else:
        for cid in changed:
            fn = registry.get(cid).fn
            if fn:
                outcomes.extend(fn(facts))
    before = {cid: fingerprint(facts, cid, current, **context) for cid in changed}
    original_heads = {f.finding_id for f in current if f.check_id in changed}
    with transaction(repo.engine) as session:
        row = repo._case(session, principal.case_id)
        live_run = session.get(RunRow, principal.run_id)
        binding = session.get(AgentCaseRow, principal.case_id)
        if (
            live_run is None
            or live_run.status not in {"running", "completed"}
            or binding is None
            or binding.run_id != principal.run_id
            or stamp_context(repo, live_run) != context
        ):
            raise Conflict("检查计算期间执行配置或口径快照变化，请重新运行")
        if row.status == "decided" or CaseFacts.model_validate_json(row.facts_json) != facts:
            raise Conflict("检查计算期间事实或案件状态变化，请重新运行")
        current = current_findings(session, principal.case_id)
        if {f.finding_id for f in current if f.check_id in changed} != original_heads:
            raise Conflict("检查计算期间结论或人工裁决发生变化，请重新读取后运行")
        if any(before[cid] != fingerprint(facts, cid, current, **context) for cid in changed):
            raise Conflict("检查计算期间绑定结论变化，请重新核验")
        previous = {(f.check_id, f.subject_key): f for f in current if f.check_id in changed}
        keys = {(f.check_id, f.subject_key) for f in outcomes}
        pending = {(q.check_id, q.subject_key) for q in repo._pending(session, principal.case_id)}
        # Removed list items/version selections still have a visible terminal audit record.
        for key, removed in previous.items():
            if key not in keys:
                outcomes.append(
                    Finding(
                        case_id=removed.case_id,
                        check_id=removed.check_id,
                        subject_key=removed.subject_key,
                        status=FindingStatus.NEEDS_HUMAN if key in pending else FindingStatus.NOT_APPLICABLE,
                        severity=removed.severity,
                        title=removed.title,
                        message="录入更正后该核验对象不再适用；原结论保留于历史链。",
                        expected="核对更正后的材料与当前有效检查对象",
                        evidence=removed.evidence,
                        producer=Producer(kind="rule", name=removed.check_id),
                    )
                )
        for finding in outcomes:
            old = previous.get((finding.check_id, finding.subject_key))
            if old:
                finding.supersedes = old.finding_id
                finding.annotations = old.annotations
            chain = apply_policies(finding, facts, policies, registry.all_specs()[finding.check_id])
            if (
                finding.check_id == "C-APR-002"
                and facts.approval is not None
                and not facts.approval_conditions
                and chain[-1].status in {FindingStatus.PASS, FindingStatus.WARN, FindingStatus.NOT_APPLICABLE}
            ):
                chain[-1].status = FindingStatus.NEEDS_HUMAN
                chain[-1].message += " 空清单仍须审核员通读批复确认。"
            if (finding.check_id, finding.subject_key) in pending:
                last = chain[-1]
                if not (last.severity == Severity.BLOCKER and last.status == FindingStatus.FAIL):
                    last.status = FindingStatus.NEEDS_HUMAN
                    last.message += " 已提交人工队列，仍须审核员明确裁决。"
            for item in chain:
                if old:
                    item.annotations = old.annotations
                append_finding(session, item, principal.run_id)
                for ref in item.policy_refs:
                    policy = next((p for p in policies if f"{p.policy_id}@{p.version}" == ref), None)
                    if policy is not None:
                        session.add(
                            PolicyHitRow(
                                finding_id=item.finding_id,
                                policy_id=policy.policy_id,
                                version=policy.version,
                                case_id=item.case_id,
                            )
                        )
        current = current_findings(session, principal.case_id)
        for cid in changed:
            stamp = session.get(AgentCheckStampRow, (principal.case_id, cid)) or AgentCheckStampRow(
                case_id=principal.case_id, check_id=cid, facts_hash=""
            )
            stamp.facts_hash = fingerprint(facts, cid, current, **context)
            session.add(stamp)
        row.status, row.report_json = "reviewing", None
        session.add(row)
        return [f for f in current if f.check_id in check_ids]
