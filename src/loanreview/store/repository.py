"""Transactional application repository for the local review workbench."""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from loanreview.api.contracts import CaseDetail, CaseSummary, DecisionRequest, DecisionResponse, UiEvent
from loanreview.config import Settings
from loanreview.report.render import render_report
from loanreview.schemas import (
    ApprovalCondition,
    CaseFacts,
    CaseStatus,
    Finding,
    FindingStatus,
    HumanDecision,
    InvoiceRegistryEntry,
    Policy,
    Producer,
    ReviewReport,
    SkillExperience,
    SkillExperienceChange,
    SkillExperienceSnapshot,
    Verdict,
)
from loanreview.schemas.common import utcnow
from loanreview.store.case_repo import transition
from loanreview.store.db import create_db, transaction
from loanreview.store.finding_repo import append_finding, current_findings
from loanreview.store.models import (
    CaseRow,
    DecisionRow,
    DocumentRow,
    EventRow,
    FindingRow,
    HumanQueueRow,
    InvoiceRow,
    PolicyHitRow,
    PolicyRow,
    RunRow,
    SwarmGrantRow,
)


def now() -> str:
    return utcnow().isoformat()


class Conflict(ValueError):
    """Operation conflicts with the persisted current revision."""


class Repository:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.engine = create_db(settings.db_url)
        from .skill_store import initialize

        initialize(self)

    def _case(self, session: Session, case_id: str) -> CaseRow:
        row = session.get(CaseRow, case_id)
        if row is None:
            raise KeyError(f"案件不存在：{case_id}")
        return row

    def _event(
        self,
        session: Session,
        case_id: str,
        title: str,
        *,
        run_id: str = "",
        kind: str = "run",
        member: str | None = None,
        severity: str = "info",
        detail: dict[str, Any] | None = None,
    ) -> None:
        event = UiEvent(
            case_id=case_id,
            run_id=run_id,
            ts=now(),
            kind=kind,
            title=title,
            member=member,
            severity=severity,
            detail=detail or {},
        )
        session.add(EventRow(case_id=case_id, run_id=run_id, payload=event.model_dump_json()))

    def publish(self, case_id: str, title: str, **kwargs: Any) -> None:
        with transaction(self.engine) as session:
            self._event(session, case_id, title, **kwargs)

    def events(self, case_id: str, after: int = 0) -> list[UiEvent]:
        with Session(self.engine) as session:
            self._case(session, case_id)
            rows = session.exec(
                select(EventRow)
                .where(EventRow.case_id == case_id, EventRow.id > after)
                .order_by(EventRow.id)
                .limit(1000)
            ).all()
            return [UiEvent.model_validate_json(r.payload).model_copy(update={"id": r.id}) for r in rows]

    def import_case(self, bundle: Any, source: Path) -> None:
        facts: CaseFacts = bundle.facts
        with transaction(self.engine) as session:
            if session.get(CaseRow, facts.case_id):
                raise Conflict("案件已存在，请直接打开已有案件")
            facts.entrusted_payment_threshold = self.settings.entrusted_payment_threshold
            facts.invoice_registry = self._invoice_registry(session, facts.case_id)
            row = CaseRow(
                case_id=facts.case_id,
                review_date=facts.review_date.isoformat(),
                created_at=now(),
                status=CaseStatus.RECEIVED.value,
                facts_json=facts.model_dump_json(),
                source_dir=str(source),
            )
            session.add(row)
            for doc in facts.documents:
                path = (source / "docs" / doc.file_name).resolve()
                if not path.is_relative_to(source.resolve()) or not path.is_file():
                    raise ValueError("材料文件路径无效")
                session.add(
                    DocumentRow(
                        doc_id=doc.doc_id,
                        case_id=facts.case_id,
                        payload=doc.model_dump_json(),
                        path=str(path),
                        blocks_json=json.dumps([b.model_dump(mode="json") for b in bundle.blocks.get(doc.doc_id, [])]),
                        fields_json=json.dumps([f.model_dump(mode="json") for f in bundle.fields.get(doc.doc_id, [])]),
                    )
                )
            row.status = transition(row.status, CaseStatus.INGESTED)
            self._event(session, facts.case_id, f"材料导入完成：{len(facts.documents)} 份单据")
            row.status = transition(row.status, CaseStatus.EXTRACTED)
            self._event(session, facts.case_id, "字段抽取完成；未识别内容保留人工检查")
            for warning in bundle.warnings:
                self._event(session, facts.case_id, str(warning), kind="anomaly", severity="warning")
            session.add(row)

    def facts(self, case_id: str) -> CaseFacts:
        with Session(self.engine) as session:
            return CaseFacts.model_validate_json(self._case(session, case_id).facts_json)

    def _invoice_registry(self, session: Session, case_id: str) -> list[InvoiceRegistryEntry]:
        return [
            InvoiceRegistryEntry(invoice_no=r.invoice_no, case_id=r.case_id, amount_with_tax=r.amount)
            for r in session.exec(select(InvoiceRow).where(InvoiceRow.case_id != case_id)).all()
        ]

    def _summary(self, session: Session, row: CaseRow) -> CaseSummary:
        facts = CaseFacts.model_validate_json(row.facts_json)
        findings = current_findings(session, row.case_id)
        report = ReviewReport.model_validate_json(row.report_json) if row.report_json else None
        borrower = facts.approval.borrower_name.value if facts.approval else None
        amount = facts.drawdown.amount.value if facts.drawdown else None
        return CaseSummary(
            case_id=row.case_id,
            review_date=row.review_date,
            status=row.status,
            orchestration=row.orchestration,
            borrower=borrower or "主体待识别",
            amount=str(amount) if amount is not None else None,
            verdict=report.verdict.value if report else None,
            pending_count=len(
                {(f.check_id, f.subject_key) for f in findings if f.status == FindingStatus.NEEDS_HUMAN}
                | {(q.check_id, q.subject_key) for q in self._pending(session, row.case_id)}
            ),
            created_at=row.created_at,
        )

    def list_cases(self) -> list[CaseSummary]:
        with Session(self.engine) as session:
            rows = session.exec(select(CaseRow).order_by(CaseRow.created_at.desc())).all()
            return [self._summary(session, row) for row in rows]

    def detail(self, case_id: str) -> CaseDetail:
        from loanreview import semantic  # ensures the full catalog is registered
        from loanreview.rules import registry

        _ = semantic
        with Session(self.engine) as session:
            row = self._case(session, case_id)
            facts = CaseFacts.model_validate_json(row.facts_json)
            return CaseDetail(
                case=self._summary(session, row),
                documents=facts.documents,
                checks=list(registry.all_specs().values()),
                events=self.events(case_id),
            )

    def findings(self, case_id: str, current: bool = True) -> list[Finding]:
        with Session(self.engine) as session:
            self._case(session, case_id)
            if current:
                return current_findings(session, case_id)
            rows = session.exec(select(FindingRow).where(FindingRow.case_id == case_id)).all()
            return [Finding.model_validate_json(row.payload) for row in rows]

    def document(self, case_id: str, doc_id: str) -> DocumentRow:
        with Session(self.engine) as session:
            row = session.get(DocumentRow, doc_id)
            if row is None or row.case_id != case_id:
                raise KeyError("单据不存在或不属于当前案件")
            return row

    def policies(self, active_only: bool = False, history: bool = False) -> list[Policy]:
        with Session(self.engine) as session:
            rows = session.exec(select(PolicyRow).order_by(PolicyRow.policy_id, PolicyRow.version)).all()
            hits = session.exec(select(PolicyHitRow)).all()
            result: dict[str, Policy] = {}
            for row in rows:
                policy = Policy.model_validate_json(row.payload)
                policy.hit_count = sum(h.policy_id == row.policy_id and h.version == row.version for h in hits)
                if not active_only or row.status == "ACTIVE":
                    result[f"{row.policy_id}:{row.version}" if history else row.policy_id] = policy
            return list(result.values())

    def skill_experiences(self, skill_id: str | None = None, history: bool = False) -> list[SkillExperience]:
        from .skill_store import list_records

        return list_records(self, skill_id, history)

    def skill_experience_history(self, experience_id: str) -> list[SkillExperience]:
        from .skill_store import history_for

        return history_for(self, experience_id)

    def skill_experience(self, experience_id: str) -> SkillExperience:
        return self.skill_experience_history(experience_id)[-1]

    def skill_decision_sources(self) -> list[dict]:
        from .skill_store import decision_sources

        return decision_sources(self)

    def propose_skill_experience(
        self,
        run_id: str,
        skill_id: str,
        context: str,
        change: SkillExperienceChange | dict,
        source: str = "sdk",
        score: float | None = None,
    ) -> SkillExperience:
        from .skill_store import propose_sdk

        return propose_sdk(self, run_id, skill_id, context, change, source, score)

    def propose_skill_from_decision(
        self,
        decision_id: str,
        skill_id: str,
        change: SkillExperienceChange | dict,
    ) -> SkillExperience:
        from .skill_store import propose_decision

        return propose_decision(self, decision_id, skill_id, change)

    def review_skill_experience(
        self,
        experience_id: str,
        action: str,
        reviewer: str,
        reason: str,
        expected_version: int,
    ) -> SkillExperience:
        from .skill_store import transition_experience

        return transition_experience(self, experience_id, action, reviewer, reason, expected_version)

    def skill_experience_snapshot(self, run_id: str) -> SkillExperienceSnapshot:
        from .skill_store import snapshot_for

        return snapshot_for(self, run_id)

    def approved_skill_experiences(
        self,
        skill_id: str | None = None,
        run_id: str | None = None,
    ) -> list[SkillExperience]:
        from .skill_store import approved

        return approved(self, skill_id, run_id)

    def begin_run(self, case_id: str, requested_mode: str = "pipeline") -> RunRow:
        from loanreview.swarm.runner import is_available

        effective_mode = "swarm" if requested_mode == "swarm" and is_available(self.settings) else "pipeline"
        with transaction(self.engine) as session:
            row = self._case(session, case_id)
            if row.status not in {"extracted", "drafted", "failed"}:
                raise Conflict("当前状态不能启动审核；请先完成待办或打开新案件")
            row.status = transition(row.status, CaseStatus.REVIEWING)
            facts = CaseFacts.model_validate_json(row.facts_json)
            facts.invoice_registry = self._invoice_registry(session, case_id)
            row.facts_json = facts.model_dump_json()
            row.report_json = None
            row.orchestration = effective_mode
            for grant in session.exec(select(SwarmGrantRow).where(SwarmGrantRow.case_id == case_id)).all():
                grant.revoked = True
                session.add(grant)
            run = RunRow(
                run_id=uuid.uuid4().hex,
                case_id=case_id,
                requested_mode=requested_mode,
                mode=effective_mode,
                status="running",
                started_at=now(),
                facts_hash=hashlib.sha256(row.facts_json.encode()).hexdigest(),
                policy_snapshot=json.dumps([p.model_dump(mode="json") for p in self.policies(active_only=True)]),
            )
            session.add(row)
            session.add(run)
            from .skill_store import freeze

            freeze(session, run)
            self._event(
                session, case_id, "蜂群审核开始" if effective_mode == "swarm" else "确定性审核开始", run_id=run.run_id
            )
            if requested_mode == "swarm" and effective_mode == "pipeline":
                self._event(
                    session,
                    case_id,
                    "蜂群尚未配置，已回退确定性审核",
                    run_id=run.run_id,
                    severity="warning",
                    detail={"requested_mode": "swarm", "effective_mode": "pipeline"},
                )
            session.flush()
            session.expunge(run)
            return run

    def _decisions(self, session: Session, case_id: str) -> list[HumanDecision]:
        rows = session.exec(select(DecisionRow).where(DecisionRow.case_id == case_id)).all()
        return [HumanDecision.model_validate_json(row.payload) for row in rows]

    def _report(self, session: Session, row: CaseRow, summary: str | None = None) -> ReviewReport:
        # Recomputing findings/verdict during adjudication or finalization must
        # preserve the human-reviewed summary. An explicit empty string still clears it.
        if summary is None:
            summary = ReviewReport.model_validate_json(row.report_json).summary if row.report_json else ""
        report = render_report(
            row.case_id,
            current_findings(session, row.case_id),
            self._decisions(session, row.case_id),
            summary,
            unresolved_escalations=bool(self._pending(session, row.case_id)),
            orchestration="swarm" if row.orchestration == "swarm" else "pipeline",
        )
        row.report_json = report.model_dump_json()
        session.add(row)
        return report

    def _pending(self, session: Session, case_id: str) -> list[HumanQueueRow]:
        return list(
            session.exec(
                select(HumanQueueRow).where(HumanQueueRow.case_id == case_id, HumanQueueRow.resolved_by.is_(None))
            ).all()
        )

    def finish_run(
        self,
        run_id: str,
        findings: list[Finding],
        *,
        conditions: list[ApprovalCondition] | None = None,
        queues: list[HumanQueueRow] | None = None,
        summary: str = "",
    ) -> None:
        from loanreview.rules import registry

        with transaction(self.engine) as session:
            run = session.get(RunRow, run_id)
            if run is None or run.status != "running":
                raise Conflict("审核运行已结束")
            row = self._case(session, run.case_id)
            if row.status != "reviewing":
                raise Conflict("案件已离开审核状态")
            if hashlib.sha256(row.facts_json.encode()).hexdigest() != run.facts_hash:
                raise Conflict("审核期间事实已更新，需重新审核")
            if set(registry.all_specs()) - {f.check_id for f in findings}:
                raise ValueError("审核结果缺少检查项，不能完成")
            if conditions is not None:
                if run.mode != "swarm":
                    raise ValueError("只有蜂群暂存提交可以更新已验证条件")
                facts = CaseFacts.model_validate_json(row.facts_json)
                from loanreview.review.conditions import validate_condition_update

                validate_condition_update(facts, conditions)
                facts.approval_conditions = conditions
                row.facts_json = facts.model_dump_json()
            for queue in queues or []:
                if queue.case_id != run.case_id:
                    raise ValueError("人工队列案件不匹配")
                session.add(HumanQueueRow(**queue.model_dump()))
            previous = {(f.check_id, f.subject_key): f for f in current_findings(session, row.case_id)}
            policies = [Policy.model_validate(p) for p in json.loads(run.policy_snapshot)]
            for finding in findings:
                if finding.case_id != run.case_id:
                    raise ValueError("审核结果案件不匹配")
                if not finding.supersedes:
                    old = previous.pop((finding.check_id, finding.subject_key), None)
                    finding.supersedes = old.finding_id if old else None
                append_finding(session, finding, run_id)
                for ref in finding.policy_refs:
                    policy_id = ref.split("@")[0]
                    policy = next((p for p in policies if f"{p.policy_id}@{p.version}" == ref), None)
                    if policy:
                        session.add(
                            PolicyHitRow(
                                finding_id=finding.finding_id,
                                policy_id=policy_id,
                                version=policy.version,
                                case_id=finding.case_id,
                            )
                        )
                self._event(
                    session,
                    run.case_id,
                    finding.title,
                    run_id=run_id,
                    kind="finding",
                    member=registry.all_specs()[finding.check_id].owner_role,
                    detail={
                        "finding_id": finding.finding_id,
                        "check_id": finding.check_id,
                        "status": finding.status.value,
                    },
                )
            # Subjects removed in a later snapshot remain visible in history, but not as unresolved current issues.
            for old in previous.values():
                retired = old.model_copy(
                    update={
                        "finding_id": uuid.uuid4().hex,
                        "supersedes": old.finding_id,
                        "status": FindingStatus.NOT_APPLICABLE,
                        "message": "本轮事实快照不再产生此检查对象",
                        "created_at": utcnow(),
                        "producer": Producer(kind="rule", name="snapshot-retirement"),
                    }
                )
                append_finding(session, retired, run_id)
            report = self._report(session, row, summary)
            pending = any(f.status == FindingStatus.NEEDS_HUMAN for f in report.findings) or bool(
                self._pending(session, row.case_id)
            )
            row.status = transition(row.status, CaseStatus.AWAITING_HUMAN if pending else CaseStatus.DRAFTED)
            run.status = "completed"
            run.ended_at = now()
            session.add(row)
            session.add(run)
            self._event(
                session,
                row.case_id,
                "审核完成，等待人工裁决" if pending else "意见书草稿已生成",
                run_id=run_id,
                detail={"verdict": report.verdict.value, "status": row.status},
                severity="action" if pending else "info",
            )

    def fail_run(self, run_id: str, reason: str) -> None:
        with transaction(self.engine) as session:
            run = session.get(RunRow, run_id)
            if run is None or run.status != "running":
                return
            row = self._case(session, run.case_id)
            row.status = transition(row.status, CaseStatus.FAILED)
            run.status, run.ended_at, run.error = "failed", now(), reason
            session.add(row)
            session.add(run)
            self._event(session, row.case_id, reason, run_id=run_id, kind="anomaly", severity="error")

    def recover_interrupted_runs(self) -> None:
        with transaction(self.engine) as session:
            # SDK teams live only in memory; completed runs cannot resume after restart either.
            for grant in session.exec(select(SwarmGrantRow).where(SwarmGrantRow.revoked.is_(False))).all():
                grant.revoked = True
                session.add(grant)
            ids = [r.run_id for r in session.exec(select(RunRow).where(RunRow.status == "running")).all()]
        for run_id in ids:
            self.fail_run(run_id, "服务重启中断了审核，可重新启动")

    def issue_swarm_tokens(self, run_id: str, members: list[str]) -> dict[str, str]:
        from .swarm_store import issue

        return issue(self, run_id, members)

    def revoke_swarm_tokens(self, run_id: str) -> None:
        from .swarm_store import revoke

        revoke(self, run_id)

    def complete_swarm_run(self, run_id: str) -> None:
        from .swarm_store import complete

        complete(self, run_id)

    def fallback_swarm_run(self, run_id: str, reason: str) -> RunRow:
        from .swarm_store import fallback

        return fallback(self, run_id, reason)

    def record_swarm_usage(self, run_id: str, input_tokens: int, output_tokens: int) -> None:
        from .swarm_store import usage

        usage(self, run_id, input_tokens, output_tokens)

    def report(self, case_id: str) -> ReviewReport:
        with Session(self.engine) as session:
            row = self._case(session, case_id)
            if not row.report_json:
                raise KeyError("意见书尚未生成")
            return ReviewReport.model_validate_json(row.report_json)

    def decide(self, finding_id: str, request: DecisionRequest) -> DecisionResponse:
        from loanreview.policy.proposer import propose_from_decision

        with transaction(self.engine) as session:
            finding_row = session.get(FindingRow, finding_id)
            if finding_row is None:
                raise KeyError("检查结论不存在")
            row = self._case(session, finding_row.case_id)
            if row.status not in {"awaiting_human", "drafted"}:
                raise Conflict("当前案件状态不允许裁决")
            old = Finding.model_validate_json(finding_row.payload)
            if finding_id not in {f.finding_id for f in current_findings(session, row.case_id)}:
                raise Conflict("结论已更新，请刷新后重新裁决")
            if old.producer.kind == "human":
                raise Conflict("该结论已裁决，不能重复提交")
            if request.action == "CONFIRM" and old.status == FindingStatus.NEEDS_HUMAN:
                raise ValueError("待人工项需要明确改判通过、不符或要求补件")
            decision = HumanDecision(case_id=row.case_id, finding_id=finding_id, **request.model_dump())
            status = {
                "OVERRIDE_PASS": FindingStatus.PASS,
                "OVERRIDE_FAIL": FindingStatus.FAIL,
                "REQUEST_DOCS": FindingStatus.FAIL,
            }.get(request.action, old.status)
            finding = Finding.model_validate(
                {
                    **old.model_dump(),
                    "finding_id": uuid.uuid4().hex,
                    "supersedes": old.finding_id,
                    "status": status,
                    "message": f"人工裁决：{request.comment}",
                    "created_at": utcnow(),
                    "expected": "补充材料：" + request.comment
                    if request.action == "REQUEST_DOCS"
                    else old.expected or "依据人工核验意见",
                    "producer": Producer(kind="human", name=request.reviewer),
                }
            )
            append_finding(session, finding, finding_row.run_id)
            session.add(
                DecisionRow(
                    decision_id=decision.decision_id,
                    case_id=row.case_id,
                    finding_id=finding_id,
                    payload=decision.model_dump_json(),
                )
            )
            for queue in self._pending(session, row.case_id):
                if (queue.check_id, queue.subject_key) == (old.check_id, old.subject_key):
                    queue.resolved_by = decision.decision_id
                    session.add(queue)
            session.flush()
            policy = None
            if decision.promote_to_policy:
                all_policies = session.exec(select(PolicyRow)).all()
                number = max((int(p.policy_id[2:]) for p in all_policies), default=0) + 1
                policy = propose_from_decision(
                    decision, old, CaseFacts.model_validate_json(row.facts_json), f"P-{number:04d}"
                )
                if policy:
                    session.add(
                        PolicyRow(
                            policy_id=policy.policy_id,
                            version=policy.version,
                            status=policy.status,
                            payload=policy.model_dump_json(),
                        )
                    )
                    self._event(session, row.case_id, f"已生成口径草案 {policy.policy_id}，等待审批", kind="policy")
                else:
                    self._event(
                        session,
                        row.case_id,
                        "无法安全生成双边口径条件，已保留裁决记录",
                        kind="policy",
                        severity="warning",
                    )
            self._report(session, row)
            self._event(
                session,
                row.case_id,
                "已记录人工裁决",
                kind="finding",
                detail={"finding_id": finding.finding_id, "decision_id": decision.decision_id},
            )
            return DecisionResponse(decision=decision, finding=finding, policy=policy)

    def adjudication_complete(self, case_id: str) -> None:
        with transaction(self.engine) as session:
            row = self._case(session, case_id)
            if row.status == "drafted":
                return
            if row.status != "awaiting_human":
                raise Conflict("案件不在人工裁决状态")
            findings = current_findings(session, case_id)
            if any(f.status == FindingStatus.NEEDS_HUMAN for f in findings) or self._pending(session, case_id):
                raise Conflict("仍有未完成的人工裁决")
            row.status = transition(row.status, CaseStatus.REVIEWING)
            self._report(session, row)
            row.status = transition(row.status, CaseStatus.DRAFTED)
            session.add(row)
            self._event(session, case_id, "裁决全部完成，意见书等待确认定稿")

    def finalize(self, case_id: str) -> None:
        with transaction(self.engine) as session:
            row = self._case(session, case_id)
            if row.status == "decided":
                return
            if row.status != "drafted":
                raise Conflict("请先完成审核及全部人工裁决")
            report = self._report(session, row)
            if report.verdict == Verdict.ESCALATE:
                raise Conflict("检查覆盖不完整或仍有待人工项目")
            facts = CaseFacts.model_validate_json(row.facts_json)
            if report.verdict == Verdict.APPROVE:
                for invoice in facts.invoices:
                    if not invoice.invoice_no.present or invoice.total_with_tax.value is None:
                        raise Conflict("发票登记字段不完整")
                    old = session.get(InvoiceRow, invoice.invoice_no.value)
                    if old and old.case_id != case_id:
                        raise Conflict("发票已被其他案件占用，请重新审核")
                    if not old:
                        session.add(
                            InvoiceRow(
                                invoice_no=invoice.invoice_no.value,
                                case_id=case_id,
                                amount=str(invoice.total_with_tax.value),
                            )
                        )
            row.status = transition(row.status, CaseStatus.DECIDED)
            session.add(row)
            self._event(session, case_id, "审核员已确认意见书定稿", detail={"verdict": report.verdict.value})

    @staticmethod
    def _validate_policy_sources(session: Session, policy: Policy) -> None:
        for source in policy.source_decision_ids:
            row = session.get(DecisionRow, source)
            if row is None:
                raise ValueError("口径必须引用已保存的人工裁决")
            decision = HumanDecision.model_validate_json(row.payload)
            if not decision.promote_to_policy:
                raise ValueError("来源人工裁决未授权沉淀为口径")
            finding = session.get(FindingRow, row.finding_id)
            if (
                finding is None
                or finding.check_id != policy.check_id
                or finding.case_id != row.case_id
                or decision.case_id != row.case_id
                or decision.finding_id != row.finding_id
            ):
                raise ValueError("口径与来源裁决检查项或案件不一致")

    def save_policy(self, policy: Policy) -> Policy:
        from loanreview.policy.store import validate_activation
        from loanreview.rules import registry

        if policy.status != "PROPOSED" or policy.approved_by:
            raise ValueError("只能保存未审批的口径草案")
        if policy.check_id not in registry.all_specs():
            raise ValueError("未知检查项")
        validate_activation(policy, registry.all_specs()[policy.check_id])
        with transaction(self.engine) as session:
            self._validate_policy_sources(session, policy)
            rows = session.exec(select(PolicyRow).where(PolicyRow.policy_id == policy.policy_id)).all()
            if rows:
                maximum = max(r.version for r in rows)
                if policy.version != maximum:
                    raise Conflict("口径版本已更新，请刷新")
                policy = policy.model_copy(update={"version": maximum + 1, "created_at": utcnow()})
            elif policy.version != 1:
                raise ValueError("新口径版本必须为1")
            session.add(
                PolicyRow(
                    policy_id=policy.policy_id,
                    version=policy.version,
                    status=policy.status,
                    payload=policy.model_dump_json(),
                )
            )
        return policy

    def set_policy_status(self, policy_id: str, status: str, reviewer: str, expected_version: int) -> Policy:
        from loanreview.policy.store import validate_activation
        from loanreview.rules import registry

        if not reviewer.strip():
            raise ValueError("审核员不能为空")
        with transaction(self.engine) as session:
            rows = session.exec(select(PolicyRow).where(PolicyRow.policy_id == policy_id)).all()
            if not rows:
                raise KeyError("口径不存在")
            latest = max(rows, key=lambda r: r.version)
            if latest.version != expected_version:
                raise Conflict("口径已更新，请检查新版本后再操作")
            policy = Policy.model_validate_json(latest.payload)
            if status == "ACTIVE":
                if policy.status != "PROPOSED":
                    raise Conflict("仅草案可以批准生效")
                validate_activation(policy, registry.all_specs()[policy.check_id])
                self._validate_policy_sources(session, policy)
                policy = Policy.model_validate(
                    {**policy.model_dump(), "status": "ACTIVE", "approved_by": reviewer, "approved_at": utcnow()}
                )
                for old in rows:
                    if old.status == "ACTIVE":
                        retired = Policy.model_validate_json(old.payload).model_copy(update={"status": "RETIRED"})
                        old.status, old.payload = "RETIRED", retired.model_dump_json()
                        session.add(old)
            else:
                if policy.status == "RETIRED":
                    return policy
                policy = policy.model_copy(update={"status": "RETIRED"})
                for old in rows:
                    if old.status == "ACTIVE":
                        retired = Policy.model_validate_json(old.payload).model_copy(update={"status": "RETIRED"})
                        old.status, old.payload = "RETIRED", retired.model_dump_json()
                        session.add(old)
            latest.status, latest.payload = policy.status, policy.model_dump_json()
            session.add(latest)
            self._event(
                session, "__policies__", f"{reviewer} 将 {policy_id} v{policy.version} 设为 {status}", kind="policy"
            )
            return policy
