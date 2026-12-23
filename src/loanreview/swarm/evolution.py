"""Approval-only adapter for the pinned SDK; no baseline or SDK memory writes.

The host attributes fixed task feedback to its assigned role. SDK generation,
staging and approval events are real; passive trajectory attribution is disabled.
"""

from __future__ import annotations

import asyncio
import copy
import json
import math
import shutil
from pathlib import Path
from typing import Any

from openjiuwen.agent_evolving.optimizer.llm_resilience import LLMInvokePolicy
from openjiuwen.agent_evolving.signal import EvolutionSignal, EvolutionTarget
from openjiuwen.agent_evolving.trajectory.processor import TrajectorySpanProcessor
from openjiuwen.core.foundation.llm import Model, ModelRequestConfig
from openjiuwen.core.single_agent.rail.base import AgentCallbackContext
from openjiuwen.harness.rails.evolution.review.runtime import EvolutionReviewRuntime
from openjiuwen.harness.rails.evolution.team_skill_evolution_rail import TeamSkillEvolutionRail
from openjiuwen.harness.schema.build_context import BuildContext
from openjiuwen.harness.schema.deep_agent_spec import register_rail_provider

from loanreview.config import Settings
from loanreview.swarm.control import LEADER, TASKS, RunControl
from loanreview.swarm.team_spec import ROLE_SKILLS, PrivateModelClientConfig, prompt


class BudgetedEvolutionModel:
    """SDK optimizers call invoke directly, outside AgentRail model hooks."""

    def __init__(self, model: Any, control: RunControl) -> None:
        self.model = model
        self.control = control
        self.lock = asyncio.Lock()

    async def invoke(self, *args: Any, **kwargs: Any) -> Any:
        async with self.lock:
            control = self.control
            if control.usage_checkpoint is not None:
                control.usage_checkpoint()
            if control.closed or control.committed or control.failed.is_set():
                raise ValueError("经验生成已停止")
            remaining = control.budget - control.tokens_in - control.tokens_out
            if remaining <= 0:
                control.fail("蜂群达到令牌预算")
                raise ValueError(control.reason)
            kwargs["max_tokens"] = min(int(kwargs.get("max_tokens") or 2048), remaining)
            try:
                response = await self.model.invoke(*args, **kwargs)
            except Exception:
                control.fail("经验模型调用失败，停止后续模型请求")
                raise ValueError(control.reason) from None
            control.add_usage(getattr(response, "usage_metadata", None))
            if control.usage_checkpoint is not None:
                control.usage_checkpoint()
            if control.failed.is_set():
                raise ValueError(control.reason)
            # SDK 0.1.19.post2's draft parser normalizes replace/merge to
            # append. Enforce the original action before that information is
            # lost; unknown formats produce no suggestion and no retry.
            filtered = copy.copy(response)
            raw = getattr(response, "content", "")
            if isinstance(raw, str) and raw.strip().startswith("```"):
                raw = "\n".join(raw.strip().splitlines()[1:-1])
            try:
                parsed = json.loads(raw)
            except (ValueError, TypeError):
                parsed = []
            items = parsed if isinstance(parsed, list) else [parsed]
            safe = [item for item in items if isinstance(item, dict) and item.get("action") == "append"
                    and item.get("target", "body") == "body" and not item.get("merge_target")
                    and not any(item.get(key) for key in ("script_filename", "script_language", "script_purpose"))
                    and isinstance(item.get("content"), str) and 5 <= len(item["content"].strip()) <= 4000]
            filtered.content = json.dumps(safe[:2], ensure_ascii=False)
            return filtered


class ApprovalOnlyTeamRail(TeamSkillEvolutionRail):
    """Restrict SDK extension points verified against 0.1.19.post2 sources."""

    def _build_experience_sharer(self, sharing_config: Any) -> None:
        # The upstream implementation permits an environment override. Never
        # import or export another user's experiences, even with that env set.
        return None

    def _register_evolution_tools(self, agent: Any) -> list[Any]:
        return []

    def _register_evolution_review_agent(self, agent: Any) -> None:
        return None

    async def before_model_call(self, ctx: AgentCallbackContext) -> None:
        # Do not advertise upstream evolution/approval tools to the model.
        return None

    async def approve_record(self, request_id: str, approved_record_ids: Any = None) -> None:
        raise ValueError("只能在工作台审批经验；SDK 文件保存已禁用")

    async def on_approve_simplify(self, request_id: str) -> None:
        raise ValueError("禁止 SDK 改写基线规范")


class EvolutionBridge:
    def __init__(self, settings: Settings, home: Path, control: RunControl) -> None:
        self.control = control
        self.pending: dict[str, str] = {}
        self.processed: set[str] = set()
        self.delivered: set[tuple[str, str]] = set()
        # SDK staging may maintain local metadata; it can only see disposable
        # copies, never project baseline files or an external sharing directory.
        root = home / "evolution_skills"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        source = Path(__file__).resolve().parents[3] / "legacy" / "skills-17-tools"
        for skill_id in ROLE_SKILLS.values():
            folder = root / skill_id
            folder.mkdir(exist_ok=True, mode=0o700)
            shutil.copyfile(source / skill_id / "SKILL.md", folder / "SKILL.md")
        model = Model(PrivateModelClientConfig(
            client_provider=settings.llm_provider, api_key=settings.llm_api_key.get_secret_value(),
            api_base=settings.llm_api_base, timeout=settings.llm_timeout_seconds,
        ), ModelRequestConfig(model=settings.llm_model_main, temperature=0.1))
        bounded = BudgetedEvolutionModel(model, control)
        policy = LLMInvokePolicy(attempt_timeout_secs=settings.llm_timeout_seconds,
                                total_budget_secs=settings.llm_timeout_seconds, max_attempts=1)
        self.rail = ApprovalOnlyTeamRail(
            str(root), llm=bounded, model=settings.llm_model_main, language="cn",
            trajectory_span_processor=TrajectorySpanProcessor(max_pending_spans=200),
            review_runtime=EvolutionReviewRuntime(), auto_save=False,
            signal_trigger=False, review_trigger=False, async_evolution=False,
            record_llm_policy=policy, evaluate_llm_policy=policy, simplify_llm_policy=policy,
            evolution_total_timeout_secs=settings.llm_timeout_seconds,
        )

    def observe(self, event_type: str, payload: dict[str, Any]) -> None:
        # Called only by the actual SDK event listener, never by model stream
        # payloads or MCP. At most one generation per fixed task per run.
        task_id = payload.get("task_id")
        feedback = payload.get("feedback")
        if (event_type == "task_revision_requested" and task_id in TASKS
                and isinstance(feedback, str) and feedback.strip()
                and not self.control.committed and not self.control.closed):
            self.pending[str(task_id)] = feedback[:8000]

    async def generate_pending(self) -> None:
        if not self.control.complete or self.control.committed:
            return
        for task_id, feedback in list(self.pending.items()):
            if task_id in self.processed:
                continue
            self.processed.add(task_id)
            member = TASKS[task_id][0]
            if not self.control.has_review_findings(member):
                continue
            if self.control.closed or self.control.failed.is_set():
                return
            skill_id = ROLE_SKILLS[member]
            signal = EvolutionSignal(
                signal_type="execution_failure", section="Troubleshooting", excerpt=feedback,
                skill_name=skill_id, context={"source": "sdk_task_review", "task_id": task_id},
            )
            # This public entry point deliberately accepts host attribution;
            # inherited Team rail staging emits normal team approval events.
            await self.rail.evolve_from_external_signals(
                signals=[signal], requires_approval=True, user_query=prompt("_evolution"),
                messages=[{"role": "user", "content": json.dumps({
                    "task_id": task_id, "feedback": feedback,
                    "tool_evidence": self.control.review_packets.get(member, {}),
                }, ensure_ascii=False)}],
            )
            await self.deliver_approvals(task_id)

    async def deliver_approvals(self, task_id: str) -> None:
        if self.control.failed.is_set() or self.control.closed:
            return
        for event in await self.rail.drain_pending_host_events():
            payload = event.payload
            if not isinstance(payload, dict) or event.type != "chat.ask_user_question":
                continue
            request_id = payload.get("request_id")
            if not isinstance(request_id, str) or not self.rail.owns_approval_request(request_id):
                continue
            pending = self.rail.approval_runtime.lookup_pending_approval_snapshot(
                request_id, rail_name="loanreview", action_name="stage_for_human",
            )
            # Read complete structured records owned by this mounted rail,
            # never the truncated question text or a model-supplied event.
            if pending is None or pending.skill_name != ROLE_SKILLS[TASKS[task_id][0]]:
                continue
            for record in pending.payload:
                patch = record.change
                key = (request_id, record.id)
                if (key in self.delivered or patch.target != EvolutionTarget.BODY or patch.action != "append"
                        or patch.script_filename or not patch.content.strip()):
                    continue
                context = json.dumps({"sdk_request_id": request_id, "sdk_record_id": record.id,
                                      "task_id": task_id, "context": record.context}, ensure_ascii=False)
                score = float(record.score) if math.isfinite(record.score) else None
                change = {"section": "method", "action": "append", "target": "experience_notes",
                          "content": patch.content}
                self.control.experience_drafts.append((pending.skill_name, context, change, score))
                self.delivered.add(key)


def _evolution_factory(params: dict[str, Any], context: BuildContext) -> ApprovalOnlyTeamRail:
    rail = context.extras.get("loanreview_evolution")
    if context.member_name != LEADER or not isinstance(rail, ApprovalOnlyTeamRail):
        raise ValueError("经验生成只能挂载到当前主审")
    return rail


def register_evolution() -> None:
    register_rail_provider("loanreview.approval_evolution", _evolution_factory)
