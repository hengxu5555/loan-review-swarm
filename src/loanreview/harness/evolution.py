"""Six-role SDK method drafts. Real SDK staging, explicit host attribution, human approval only."""

from __future__ import annotations

import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

from openjiuwen.agent_evolving.optimizer.llm_resilience import LLMInvokePolicy
from openjiuwen.agent_evolving.signal import EvolutionSignal, EvolutionTarget
from openjiuwen.agent_evolving.trajectory.processor import TrajectorySpanProcessor
from openjiuwen.core.foundation.llm import Model, ModelRequestConfig
from openjiuwen.harness.rails.evolution.review.runtime import EvolutionReviewRuntime
from openjiuwen.harness.schema.build_context import BuildContext
from openjiuwen.harness.schema.deep_agent_spec import register_rail_provider
from sqlmodel import Session, select

from loanreview.fields.store import FieldSubmissionRow
from loanreview.harness.roles import REPO, load_all, load_task_graph
from loanreview.harness.settings import Settings
from loanreview.rules import registry
from loanreview.schemas import SkillExperienceSnapshot
from loanreview.semantic import judges as _semantic_catalog  # noqa: F401 — register semantic check owners
from loanreview.store.models import FindingRow, RunRow
from loanreview.store.repository import Repository
from loanreview.swarm.control import RunControl
from loanreview.swarm.evolution import ApprovalOnlyTeamRail, BudgetedEvolutionModel
from loanreview.swarm.team_spec import PrivateModelClientConfig

ROLE_SKILLS = {role: card.skills[0] for role, card in load_all().items()}
TASKS = {task["task_id"]: task for task in load_task_graph()}


def experience_prompt(role: str, snapshot: SkillExperienceSnapshot | None) -> str:
    """Only approved entries already frozen for this run may influence its role prompt."""
    if role not in ROLE_SKILLS:
        raise ValueError("未知角色")
    if snapshot is None:
        return ""
    items = [item for item in snapshot.items if item.status == "active" and item.skill_id == ROLE_SKILLS[role]]
    if not items:
        return ""
    return (
        "\n\n本次运行已冻结的人工批准方法经验。仅指导调查与表述，不改规则、字段事实、权限或结论。\n"
        f"运行 {snapshot.run_id}；快照 {snapshot.content_hash}\n"
        + "\n".join(f"经验 {item.id} v{item.version}：{item.change.content}" for item in items)
    )


class AgentEvolutionBridge:
    def __init__(self, settings: Settings, home: Path, control: RunControl) -> None:
        self.control = control
        self.enabled = settings.skill_evolution_enabled
        self.rail: ApprovalOnlyTeamRail | None = None
        self.pending: dict[str, str] = {}
        self.completed: set[str] = set()
        self.processed: set[str] = set()
        self.delivered: set[tuple[str, str]] = set()
        self.run_id: str | None = None
        if not self.enabled:
            return
        root = home / "evolution_skills"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        for skill_id in ROLE_SKILLS.values():
            folder = root / skill_id
            folder.mkdir(exist_ok=True, mode=0o700)
            shutil.copyfile(REPO / "skills" / skill_id / "SKILL.md", folder / "SKILL.md")
        timeout = min(60, settings.case_timeout_s)
        model = Model(
            PrivateModelClientConfig(
                client_provider=settings.main.provider,
                api_key=settings.main.api_key.get_secret_value(),
                api_base=settings.main.api_base,
                timeout=timeout,
            ),
            ModelRequestConfig(model=settings.main.model, temperature=settings.main.temperature),
        )
        bounded = BudgetedEvolutionModel(model, control)
        policy = LLMInvokePolicy(attempt_timeout_secs=timeout, total_budget_secs=timeout, max_attempts=1)
        self.rail = ApprovalOnlyTeamRail(
            str(root),
            llm=bounded,
            model=settings.main.model,
            language="cn",
            trajectory_span_processor=TrajectorySpanProcessor(max_pending_spans=200),
            review_runtime=EvolutionReviewRuntime(),
            auto_save=False,
            signal_trigger=False,
            review_trigger=False,
            async_evolution=False,
            record_llm_policy=policy,
            evaluate_llm_policy=policy,
            simplify_llm_policy=policy,
            evolution_total_timeout_secs=timeout,
        )

    def observe(self, event_type: str, payload: dict[str, Any]) -> None:
        """Host must call from the actual SDK event listener, never from streamed model text."""
        if not self.enabled or self.control.closed or self.control.committed or self.control.failed.is_set():
            return
        task_id = payload.get("task_id")
        if not isinstance(task_id, str) or task_id not in TASKS:
            return
        if payload.get("member_name") not in {None, TASKS[task_id]["assignee"]}:
            return
        if event_type in {"task_completed", "task_verified"}:
            self.completed.add(task_id)
        elif event_type in {"task_revision_requested", "task_started"}:
            self.completed.discard(task_id)
        feedback = payload.get("feedback")
        if event_type == "task_revision_requested" and isinstance(feedback, str) and feedback.strip():
            self.pending[task_id] = feedback[:6000]

    def _evidence(self, repo: Repository, run_id: str, member: str) -> list[dict[str, Any]]:
        with Session(repo.engine) as session:
            run = session.get(RunRow, run_id)
            if run is None or run.mode != "agents" or run.status not in {"running", "completed"}:
                return []
            if member == "doc_clerk":
                return self._submission_evidence(session, run)
            ids = {row.finding_id for row in session.exec(select(FindingRow).where(FindingRow.run_id == run_id)).all()}
            case_id = run.case_id
        specs = registry.all_specs()
        findings = [
            item
            for item in repo.findings(case_id)
            if item.finding_id in ids and item.check_id in specs and specs[item.check_id].owner_role == member
        ]
        return [
            {
                "finding_id": item.finding_id,
                "check_id": item.check_id,
                "status": item.status.value,
                "message": item.message[:600],
                "evidence": [e.model_dump(mode="json") for e in item.evidence[:4]],
            }
            for item in findings[:20]
        ]

    @staticmethod
    def _submission_evidence(session: Session, run: RunRow) -> list[dict[str, Any]]:
        # Old/unattributed rows are intentionally excluded; timestamps are not run provenance.
        rows = session.exec(
            select(FieldSubmissionRow)
            .where(
                FieldSubmissionRow.run_id == run.run_id,
                FieldSubmissionRow.case_id == run.case_id,
                FieldSubmissionRow.actor == "doc_clerk",
            )
            .order_by(FieldSubmissionRow.id.desc())
            .limit(40)
        ).all()
        result = []
        for row in reversed(rows):
            try:
                raw = json.loads(row.input_json)
            except (TypeError, ValueError):
                raw = {}
            cited = raw.get("refs", []) if isinstance(raw, dict) else []
            refs = [
                ref for ref in cited[:30]
                if isinstance(ref, str) and re.fullmatch(r"D\d{2,}:L[1-9]\d*\.[1-9]\d*", ref)
            ] if isinstance(cited, list) else []
            result.append({
                "source": "field_submission", "submission_id": row.id, "run_id": run.run_id,
                "doc_id": row.doc_id, "field_key": row.key[:80], "accepted": row.accepted,
                "code": row.code[:80], "refs": refs,
            })
        return result

    async def generate_pending(self, repo: Repository, run_id: str) -> list[str]:
        if (
            not self.enabled
            or self.rail is None
            or self.control.closed
            or self.control.committed
            or self.control.failed.is_set()
            or not self.control.created
            or not set(TASKS) <= self.completed
            or self.control.tokens_in + self.control.tokens_out <= 0
        ):
            return []
        if self.run_id is not None and self.run_id != run_id:
            raise ValueError("经验桥不能跨运行复用")
        self.run_id = run_id
        published = []
        for task_id, feedback in list(self.pending.items()):
            if task_id in self.processed:
                continue
            member = TASKS[task_id]["assignee"]
            evidence = self._evidence(repo, run_id, member)
            if not evidence:
                continue
            self.processed.add(task_id)
            if self.control.failed.is_set() or self.control.closed:
                break
            signal = EvolutionSignal(
                signal_type="execution_failure",
                section="Troubleshooting",
                excerpt=feedback,
                skill_name=ROLE_SKILLS[member],
                context={"source": "sdk_task_review", "task_id": task_id},
            )
            await self.rail.evolve_from_external_signals(
                signals=[signal],
                requires_approval=True,
                user_query="仅提出可复核的方法或表述建议。不得改规则、权限、身份或审查结论；所有建议等待人工审批。",
                messages=[
                    {
                        "role": "user",
                        "content": json.dumps(
                            {"task_id": task_id, "feedback": feedback, "persisted_evidence": evidence},
                            ensure_ascii=False,
                        ),
                    }
                ],
            )
            published.extend(await self._publish(repo, run_id, task_id))
        return published

    async def _publish(self, repo: Repository, run_id: str, task_id: str) -> list[str]:
        if self.rail is None or self.control.failed.is_set() or self.control.closed:
            return []
        ids = []
        skill_id = ROLE_SKILLS[TASKS[task_id]["assignee"]]
        for event in await self.rail.drain_pending_host_events():
            payload = event.payload
            if event.type != "chat.ask_user_question" or not isinstance(payload, dict):
                continue
            request_id = payload.get("request_id")
            if not isinstance(request_id, str) or not self.rail.owns_approval_request(request_id):
                continue
            pending = self.rail.approval_runtime.lookup_pending_approval_snapshot(
                request_id, rail_name="loanreview", action_name="stage_for_human"
            )
            if pending is None or pending.skill_name != skill_id:
                continue
            for record in pending.payload:
                patch, key = record.change, (request_id, record.id)
                if (
                    key in self.delivered
                    or patch.target != EvolutionTarget.BODY
                    or patch.action != "append"
                    or patch.script_filename
                    or not 5 <= len(patch.content.strip()) <= 4000
                ):
                    continue
                context = json.dumps(
                    {
                        "sdk_request_id": request_id,
                        "sdk_record_id": record.id,
                        "task_id": task_id,
                        "context": record.context[:4000],
                    },
                    ensure_ascii=False,
                )
                item = repo.propose_skill_experience(
                    run_id,
                    skill_id,
                    context,
                    {"section": "method", "action": "append", "target": "experience_notes", "content": patch.content},
                    score=float(record.score) if math.isfinite(record.score) else None,
                )
                self.delivered.add(key)
                ids.append(item.id)
        return ids


def _factory(params: dict[str, Any], context: BuildContext) -> ApprovalOnlyTeamRail:
    rail = context.extras.get("loanreview_agent_evolution")
    if context.member_name != "chief_reviewer" or not isinstance(rail, ApprovalOnlyTeamRail):
        raise ValueError("新版经验生成只能挂载到当前主审")
    return rail


def register_evolution() -> None:
    register_rail_provider("loanreview.agent_approval_evolution", _factory)
