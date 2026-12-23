"""Audited, scoped MCP tool implementations shared by transport and tests."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlmodel import Session, select

from loanreview.llm.structured import StructuredClient, Usage, configured
from loanreview.mcp_server.guards import Principal
from loanreview.policy.apply import apply_policies
from loanreview.review.conditions import validate_condition_update
from loanreview.rules import registry
from loanreview.schemas import (
    Annotation,
    ApprovalCondition,
    CaseFacts,
    CheckKind,
    Finding,
    FindingStatus,
    HumanDecision,
    Policy,
    Producer,
    Severity,
)
from loanreview.schemas.common import utcnow
from loanreview.semantic import run_semantic
from loanreview.store.db import transaction
from loanreview.store.finding_repo import append_finding, current_findings
from loanreview.store.models import CacheRow, DecisionRow, FindingRow, HumanQueueRow, PolicyRow, RunRow, ToolCallRow
from loanreview.store.repository import Conflict, Repository, now


class ReviewTools:
    def __init__(self, repo: Repository, principal: Principal, *, audit_repo: Repository | None = None):
        self.repo = repo
        self.principal = principal
        self.audit_repo = audit_repo or repo

    @staticmethod
    def _dependencies(facts: CaseFacts, check_ids: list[str], findings: list[Finding]) -> str:
        bound = {c.bound_check_id for c in facts.approval_conditions} if "C-APR-002" in check_ids else set()
        return json.dumps(sorted(f.finding_id for f in findings if f.check_id in bound))

    def audit(self, tool: str, success: bool, detail: str = "") -> None:
        with transaction(self.audit_repo.engine) as session:
            session.add(
                ToolCallRow(
                    case_id=self.principal.case_id,
                    actor=self.principal.actor,
                    tool=tool,
                    at=now(),
                    success=success,
                    detail=((f"run:{self.principal.run_id};" if self.principal.run_id else "") + detail)[:300],
                )
            )

    def rules_run(
        self,
        case_id: str,
        actor: str,
        check_ids: list[str],
        semantic: bool = False,
        *,
        frozen_policies: list[Policy] | None = None,
    ) -> dict[str, Any]:
        self.principal.require(case_id, actor)
        if not check_ids or len(check_ids) > 20 or len(set(check_ids)) != len(check_ids):
            raise ValueError("检查列表应为1至20个不重复检查项")
        for cid in check_ids:
            self.principal.owner(cid)
            deterministic = registry.all_specs()[cid].kind == CheckKind.DETERMINISTIC
            if deterministic == semantic:
                raise ValueError("检查类型与工具不一致")
        policies = self.repo.policies(active_only=True) if frozen_policies is None else frozen_policies
        facts = self.repo.facts(case_id)
        cache_input = (
            facts.model_dump_json()
            + json.dumps([p.model_dump(mode="json") for p in policies], sort_keys=True)
            + str([(cid, registry.all_specs()[cid].version) for cid in sorted(check_ids)])
        )
        cache_input += str(
            (
                self.principal.run_id,
                self.repo.settings.llm_model_main,
                self.repo.settings.llm_enabled,
                self.repo.settings.semantic_pass_threshold,
            )
        )
        with Session(self.repo.engine) as session:
            row = self.repo._case(session, case_id)
            if row.status not in {"extracted", "reviewing"}:
                raise Conflict("此案件当前状态不允许工具重跑检查")
            current = current_findings(session, case_id)
            dependencies = self._dependencies(facts, check_ids, current)
            key = hashlib.sha256((actor + str(sorted(check_ids)) + cache_input + dependencies).encode()).hexdigest()
            cached = session.get(CacheRow, key)
            if cached:
                items = [f.model_dump(mode="json") for f in current if f.check_id in check_ids]
                return {"count": len(items), "findings": items}
        # Model I/O must never hold SQLite's write lock across concurrent members.
        findings = []
        if semantic:
            if self.principal.run_id:
                with Session(self.audit_repo.engine) as usage_session:
                    run = usage_session.get(RunRow, self.principal.run_id)
                    if run is None or run.tokens_in + run.tokens_out >= self.repo.settings.swarm_token_budget:
                        raise ValueError("运行令牌预算已耗尽，拒绝再次调用模型")

            def record_usage(usage: Usage) -> None:
                if self.principal.run_id:
                    self.audit_repo.record_swarm_usage(self.principal.run_id, usage.input_tokens, usage.output_tokens)

            client = (
                StructuredClient(self.repo.settings, usage_sink=record_usage)
                if configured(self.repo.settings)
                else None
            )
            findings = run_semantic(
                facts, check_ids, current, self.repo.settings.semantic_pass_threshold, client=client
            )
        else:
            for cid in check_ids:
                check = registry.get(cid).fn
                if check:
                    findings.extend(check(facts))
        with transaction(self.repo.engine) as session:
            row = self.repo._case(session, case_id)
            if row.status not in {"extracted", "reviewing"} or CaseFacts.model_validate_json(row.facts_json) != facts:
                raise Conflict("计算期间案件状态或事实变化，请重新读取")
            current = current_findings(session, case_id)
            if self._dependencies(facts, check_ids, current) != dependencies:
                raise Conflict("计算期间绑定检查结论变化，请重新核验条件")
            if session.get(CacheRow, key):
                items = [f.model_dump(mode="json") for f in current if f.check_id in check_ids]
                return {"count": len(items), "findings": items}
            previous = {(f.check_id, f.subject_key): f for f in current}
            result = []
            for finding in findings:
                old = previous.get((finding.check_id, finding.subject_key))
                if old:
                    finding.supersedes = old.finding_id
                chain = apply_policies(finding, facts, policies, registry.all_specs()[finding.check_id])
                for item in chain:
                    append_finding(session, item, "mcp")
                result.append(chain[-1].model_dump(mode="json"))
            session.add(CacheRow(key=key, findings_json=json.dumps(result)))
            return {"count": len(result), "findings": result}

    def _finding(self, session: Session, finding_id: str, actor: str) -> Finding:
        row = session.get(FindingRow, finding_id)
        if row is None:
            raise KeyError("结论不存在")
        self.principal.require(row.case_id, actor)
        finding = Finding.model_validate_json(row.payload)
        if self.principal.actor != "chief_reviewer":
            self.principal.owner(finding.check_id)
        if finding_id not in {f.finding_id for f in current_findings(session, row.case_id)}:
            raise Conflict("结论已更新，请重新读取")
        case = self.repo._case(session, row.case_id)
        if case.status == "decided":
            raise Conflict("已定稿案件不允许修改")
        return finding

    def annotate(self, finding_id: str, actor: str, note: str) -> Finding:
        if not 1 <= len(note.strip()) <= 1000:
            raise ValueError("说明长度应为1至1000字")
        with transaction(self.repo.engine) as session:
            old = self._finding(session, finding_id, actor)
            new = old.model_copy(
                update={
                    "finding_id": uuid.uuid4().hex,
                    "supersedes": old.finding_id,
                    "created_at": utcnow(),
                    "annotations": [*old.annotations, Annotation(author=actor, text=note)],
                }
            )
            append_finding(session, new, "mcp")
            return new

    def escalate(self, finding_id: str, actor: str, reason: str) -> Finding:
        if not 2 <= len(reason.strip()) <= 1000:
            raise ValueError("请填写升级原因")
        with transaction(self.repo.engine) as session:
            old = self._finding(session, finding_id, actor)
            blocker_fail = old.severity == Severity.BLOCKER and old.status == FindingStatus.FAIL
            new = old.model_copy(
                update={
                    "finding_id": uuid.uuid4().hex,
                    "supersedes": old.finding_id,
                    "created_at": utcnow(),
                    "status": old.status if blocker_fail else FindingStatus.NEEDS_HUMAN,
                    "annotations": [*old.annotations, Annotation(author=actor, text="升级人工：" + reason)],
                    "producer": old.producer if blocker_fail else Producer(kind="agent", name=actor),
                }
            )
            append_finding(session, new, "mcp")
            session.add(
                HumanQueueRow(
                    id=uuid.uuid4().hex,
                    case_id=old.case_id,
                    check_id=old.check_id,
                    subject_key=old.subject_key,
                    reason=reason,
                )
            )
            self.repo._event(session, old.case_id, "人工升级：" + reason, kind="message", severity="action")
            return new

    def conditions_save(self, case_id: str, actor: str, conditions: list[ApprovalCondition]) -> dict[str, int]:
        self.principal.require(case_id, actor)
        if actor != "condition_analyst":
            raise PermissionError("仅批复条件解析员可以保存条件")
        facts = self.repo.facts(case_id)
        validate_condition_update(facts, conditions)
        docs = {d.doc_id: d for d in facts.documents}
        for cond in conditions:
            evidence = cond.evidence
            doc = docs.get(evidence.doc_id)
            if doc is None or evidence.page > doc.pages or doc.doc_type.value != "credit_approval":
                raise ValueError("条件证据必须指向本案批复的有效页")
            if cond.bound_check_id and cond.bound_check_id not in registry.all_specs():
                raise ValueError("未知检查项")
            if cond.text not in cond.evidence.text or not cond.cond_id.startswith(case_id + ":cond:"):
                raise ValueError("条件编号或原文不匹配")
            blocks = json.loads(self.repo.document(case_id, evidence.doc_id).blocks_json)
            if not evidence.text.strip() or not any(
                evidence.text in b["text"] and b["page"] == evidence.page for b in blocks
            ):
                raise ValueError("条件证据原文无法在材料中核实")
            if evidence.bbox and not any(
                evidence.text in b["text"] and b["page"] == evidence.page and evidence.bbox.model_dump() == b["bbox"]
                for b in blocks
            ):
                raise ValueError("条件证据坐标与原文锚点不一致")
        with transaction(self.repo.engine) as session:
            row = self.repo._case(session, case_id)
            if row.status not in {"extracted", "reviewing"}:
                raise Conflict("当前状态不能保存批复条件")
            if current_findings(session, case_id):
                raise Conflict("检查开始后不能改写批复条件")
            if CaseFacts.model_validate_json(row.facts_json) != facts:
                raise Conflict("保存期间条件事实变化，请重新读取")
            facts.approval_conditions = conditions
            row.facts_json = facts.model_dump_json()
            session.add(row)
        return {"count": len(conditions)}

    def report_draft(self, case_id: str, actor: str, summary: str) -> dict[str, Any]:
        self.principal.require(case_id, actor)
        self.principal.leader()
        if len(summary) > 600:
            raise ValueError("摘要不得超过600字")
        with transaction(self.repo.engine) as session:
            row = self.repo._case(session, case_id)
            if row.status == "decided":
                raise Conflict("已定稿意见书不允许蜂群修改")
            report = self.repo._report(session, row, summary)
            return report.model_dump(mode="json")

    @staticmethod
    def page(items: list[Any], offset: int, limit: int) -> dict[str, Any]:
        if offset < 0 or not 1 <= limit <= 50:
            raise ValueError("offset不能为负，limit应为1至50")
        end = min(offset + limit, len(items))
        return {"count": len(items), "items": items[offset:end], "next_offset": end if end < len(items) else None}

    def doc_get_fields(self, doc_id: str, offset: int, limit: int) -> dict[str, Any]:
        row = self.repo.document(self.principal.case_id, doc_id)
        return self.page(json.loads(row.fields_json), offset, limit)

    def doc_get_text(self, doc_id: str, page: int, offset: int, limit: int) -> dict[str, Any]:
        row = self.repo.document(self.principal.case_id, doc_id)
        doc = json.loads(row.payload)
        if not 1 <= page <= doc["pages"]:
            raise ValueError("无效页码")
        blocks = [b for b in json.loads(row.blocks_json) if b["page"] == page]
        result = self.page(blocks, offset, limit)
        kept, size = [], 0
        for block in result["items"]:
            if kept and size + len(block["text"]) + 1 > 8000:
                break
            copied = dict(block)
            copied["text"] = copied["text"][: 8000 - size]
            kept.append(copied)
            size += len(copied["text"]) + 1
        end = offset + len(kept)
        return {
            "count": len(blocks),
            "items": kept,
            "text": "\n".join(b["text"] for b in kept),
            "next_offset": end if end < len(blocks) else None,
        }

    def evidence_get(self, finding_id: str) -> dict[str, Any]:
        with Session(self.repo.engine) as session:
            row = session.get(FindingRow, finding_id)
            if row is None:
                raise KeyError("结论不存在")
            self.principal.require(row.case_id)
            finding = Finding.model_validate_json(row.payload)
        contexts = []
        for evidence in finding.evidence[:50]:
            row = self.repo.document(finding.case_id, evidence.doc_id)
            text = "\n".join(b["text"] for b in json.loads(row.blocks_json) if b["page"] == evidence.page)
            index = text.find(evidence.text)
            snippet = text[max(0, index - 200) : index + len(evidence.text) + 200] if index >= 0 else ""
            contexts.append(
                {
                    "evidence": evidence.model_dump(mode="json"),
                    "context": snippet[:8400],
                    "page_image": f"/api/cases/{finding.case_id}/documents/{evidence.doc_id}/pages/{evidence.page}.png",
                }
            )
        return {"finding": finding.model_dump(mode="json"), "contexts": contexts}

    def conditions_get(self, case_id: str) -> dict[str, Any]:
        self.principal.require(case_id, "condition_analyst")
        facts = self.repo.facts(case_id)
        candidates = [f.model_dump(mode="json") for f in facts.approval.conditions_text] if facts.approval else []
        return {
            "count": len(candidates),
            "candidates": candidates,
            "conditions": [c.model_dump(mode="json") for c in facts.approval_conditions],
        }

    def policy_search(self, check_id: str, offset: int, limit: int) -> dict[str, Any]:
        if check_id not in registry.all_specs():
            raise ValueError("未知检查项")
        items = [p.model_dump(mode="json") for p in self.repo.policies(active_only=True) if p.check_id == check_id]
        return self.page(items, offset, limit)

    def decisions_list(self, case_id: str, offset: int, limit: int) -> dict[str, Any]:
        self.principal.require(case_id)
        with Session(self.repo.engine) as session:
            items = [d.model_dump(mode="json") for d in self.repo._decisions(session, case_id)]
        return self.page(items, offset, limit)

    def policy_propose(self, decision_id: str, actor: str) -> dict[str, Any]:
        from loanreview.policy.proposer import propose_from_decision

        with transaction(self.repo.engine) as session:
            row = session.get(DecisionRow, decision_id)
            if row is None:
                raise KeyError("人工裁决不存在")
            self.principal.require(row.case_id, actor)
            decision = HumanDecision.model_validate_json(row.payload)
            if not decision.promote_to_policy:
                raise ValueError("该人工裁决未授权沉淀为口径")
            finding_row = session.get(FindingRow, row.finding_id)
            if finding_row is None:
                raise ValueError("来源结论缺失")
            if actor != "chief_reviewer":
                self.principal.owner(finding_row.check_id)
            all_policies = session.exec(select(PolicyRow)).all()
            for existing in all_policies:
                policy = Policy.model_validate_json(existing.payload)
                if decision_id in policy.source_decision_ids:
                    return policy.model_dump(mode="json")
            decision = HumanDecision.model_validate_json(row.payload)
            facts = self.repo.facts(row.case_id)
            number = max((int(p.policy_id[2:]) for p in all_policies), default=0) + 1
            policy = propose_from_decision(
                decision, Finding.model_validate_json(finding_row.payload), facts, f"P-{number:04d}"
            )
            if policy is None:
                raise ValueError("该裁决不能生成安全口径草案")
            session.add(
                PolicyRow(
                    policy_id=policy.policy_id,
                    version=policy.version,
                    status=policy.status,
                    payload=policy.model_dump_json(),
                )
            )
            return policy.model_dump(mode="json")
