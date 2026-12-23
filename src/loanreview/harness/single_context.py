"""Real single DeepAgent/session baseline with host-rotated role capabilities.

The fixed SwarmFlow program supplies trusted stage order (cap=1); it does not
create worker agents. One main model sees one continuous SDK conversation. No
role union, oracle fields, shell, memory reset or scripted business results.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal, cast

from openjiuwen.agent_teams.workflow.engine.backends.base import AgentResult
from pydantic import ValidationError

from loanreview.harness.budget import BudgetCheckpoint
from loanreview.harness.flow_runner import (
    _NODE,
    FlowBackend,
    FlowControl,
    HumanRequired,
    _durable_result,
    _parse,
    _schema,
    workflow_args,
)
from loanreview.harness.officer import Officer
from loanreview.harness.roles import REPO, load_all
from loanreview.harness.run_case import RunResult, configured
from loanreview.harness.settings import Settings
from loanreview.harness.single import build_single_spec
from loanreview.harness.stage_runtime import StageRuntime, register_stage_guard
from loanreview.harness.trajectory import Trajectory
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.confirmations import issue_tool_confirmation, snapshot_tool_confirmation
from loanreview.store.agent_store import begin_agent_run, finish_agent_run, open_agent_case, revoke_agent_tokens
from loanreview.store.repository import Repository


class SingleContextBackend(FlowBackend):
    runtime: Any  # StageRuntime replaces FlowBackend transport; same confirmation protocol.
    def __init__(self, **kwargs: Any):
        super().__init__(**kwargs)
        self.agent: Any = None
        self.session: Any = None
        self.previous_role: str | None = None

    async def _agent(self) -> None:
        if self.agent is not None:
            return
        register_stage_guard()
        spec, context = build_single_spec("chief_reviewer", self.settings, self.run_id,
                                          self.control, self.runtime, self.trajectory)
        spec.mcps = []
        spec.system_prompt = (
            "你在一个连续会话中完成放款审核。固定阶段由可信宿主依次指定。"
            "仅当前阶段的角色、工具与权限有效；历史角色信息不授予当前权限。"
            "原文先行，判断通过真实工具完成；不得从常识填字段或自行声明通过。"
            "裁决、口径激活与定稿必须等待本次人工确认，不记住同意。"
        )
        spec.max_iterations = max(card.max_iterations for card in load_all().values())
        for rail in spec.rails:
            if rail.type == "loanreview.role_guard":
                rail.type = "loanreview.stage_guard"
        context.extras["loanreview_stage_runtime"] = self.runtime
        self.agent = spec.build(context)

    async def run(self, prompt: str, opts: dict[str, Any], schema_json: dict[str, Any] | None,
                  *, call_key: str | None = None) -> AgentResult:
        self.checkpoint_usage()
        label = opts.get("label")
        node_key = f"{label}:{call_key}"
        if label not in self.roles or not call_key or node_key in self.calls:
            raise ValueError("未知或重复阶段，模型不能选择下一阶段")
        self.calls.add(node_key)
        role = self.roles[label]
        schema = _schema(schema_json)
        await self._agent()
        try:
            await self.runtime.activate(role, self.agent)
        except Exception:
            self.control.fail("单上下文阶段授权失败")
            raise
        self.previous_role = role
        token = _NODE.set(node_key)
        self.trajectory.write("single_context_stage_started", {"task_id": label, "member_name": role})
        query: Any = {"query": prompt + "\n当前阶段完成后只输出符合下列schema的JSON；不使用Markdown。\n"
                      + json.dumps(schema, ensure_ascii=False)}
        try:
            for _ in range(load_all()[role].max_iterations):
                terminal, resume = None, None
                # 0.1.22 closes the stream queue after each turn. New stream
                # wrapper, same conversation key and ContextEngine; no clear,
                # new agent or history reset occurs between host stages.
                from openjiuwen.core.session.agent import create_agent_session
                self.session = create_agent_session(session_id=self.run_id, card=self.agent.card)
                await self.session.pre_run(inputs=query)
                try:
                    async for chunk in self.agent.stream(query, session=self.session):
                        self.trajectory.chunk(chunk)
                        kind = chunk.get("type") if isinstance(chunk, dict) else getattr(chunk, "type", None)
                        payload = chunk.get("payload") if isinstance(chunk, dict) else getattr(chunk, "payload", None)
                        if kind == "__interaction__":
                            if resume is not None:
                                raise ValueError("同轮出现多个未恢复确认")
                            resume = await self._confirm(chunk, role)
                        elif kind == "answer" and isinstance(payload, dict):
                            answer = payload.get("output", payload.get("content"))
                            if isinstance(answer, str):
                                terminal = answer
                finally:
                    await self.session.post_run()
                self.checkpoint_usage()
                if resume is not None:
                    query = resume
                    continue
                if terminal is None:
                    raise ValueError("缺少当前阶段结构化结果")
                value = _parse(terminal, schema)
                if label == "pending":
                    ids, _ = self._pending()
                    if len(value.get("items", [])) != len(ids) or set(value.get("items", [])) != set(ids):
                        raise ValueError("模型待办与持久数据库不符")
                self.trajectory.write("single_context_stage_finished", {"task_id": label, "member_name": role,
                                                                       "status": "completed"})
                return AgentResult(structured=value, tokens=self.control.node_tokens.get(node_key, 0))
            raise ValueError("单上下文阶段交互超过上限")
        except HumanRequired:
            self.awaiting_human = True
            return AgentResult(skipped=True)
        except Exception:
            # SDK retry exhaustion can otherwise become a skipped flow node.
            # A technical stage failure must not masquerade as pending human.
            self.control.fail("单上下文阶段执行失败")
            raise
        finally:
            _NODE.reset(token)

    async def aclose(self) -> None:
        # Release stages first; a cancelled HTTP request may still be running
        # in the server thread. The cross-process gate drains it before revoke.
        await self.runtime.close()
        for cleanup in (self.agent.cleanup_task_resources if self.agent is not None else None,
                        self.session.post_run if self.session is not None else None):
            if cleanup is not None:
                try:
                    async with asyncio.timeout(10):
                        await cleanup()
                except Exception:
                    self.cleanup_failed = True
                    self.control.fail("单上下文资源回收失败")
        await super().aclose()


async def run_single_context(case_dir: Path, *, repo: Repository, out_dir: Path,
                   settings: Settings | None = None, officer: Officer | None = None) -> RunResult:
    try:
        settings = settings or Settings()
    except ValidationError:
        return RunResult("not_configured", message="单上下文基线 未运行：模型尚未配置完整。", scope="single_context")
    if not configured(settings):
        return RunResult("not_configured", message="单上下文基线 未运行：模型或预算配置无效。", scope="single_context")

    from openjiuwen.agent_teams.paths import reset_task_openjiuwen_home, set_task_openjiuwen_home
    from openjiuwen.agent_teams.workflow.engine import run_workflow
    from openjiuwen.agent_teams.workflow.engine.budget import BudgetLedger

    case_id = open_agent_case(repo, case_dir)
    run = begin_agent_run(repo, case_id)
    control = FlowControl(settings.token_budget)
    checkpoint = BudgetCheckpoint(repo, run.run_id, control)
    start = time.monotonic()
    tokens: dict[str, str] = {}
    reviewers: dict[str, str] = {}
    runtime = backend = trajectory = None
    owns = False
    status: Literal["completed", "awaiting_human", "failed"] = "failed"
    message = "单上下文基线 未完成"
    total_in = total_out = 0
    home_path = settings.openjiuwen_home / run.run_id
    home = set_task_openjiuwen_home(str(home_path.resolve()))

    def issue(rid: str, role: str, tool: str, args: dict[str, Any], call_id: str, snapshot: str) -> str:
        if (rid != run.run_id or role != "chief_reviewer" or runtime is None
                or runtime.role != "chief_reviewer" or call_id not in reviewers):
            raise ValueError("缺少本案对应工具调用的真实确认")
        return issue_tool_confirmation(repo, AgentPrincipal(role, case_id, rid), tool, args,
                                       call_id, reviewers.pop(call_id), snapshot)

    try:
        async with asyncio.timeout(settings.case_timeout_s):
            tokens = {}  # StageRuntime issues exactly one current-role lease.
            owns = True
            home_path.mkdir(parents=True, exist_ok=True, mode=0o700)
            trajectory = Trajectory(out_dir / run.run_id / "trajectory.jsonl", [
                settings.main.api_key.get_secret_value(), settings.reader.api_key.get_secret_value(), *tokens.values()])
            trajectory.write("single_context_started", {"status": "no_verifier_or_challenger"})
            runtime = StageRuntime(repo, case_id, run.run_id, settings, control, issuer=issue,
                snapshotter=lambda rid, role, tool, args: snapshot_tool_confirmation(
                    repo, AgentPrincipal(role, case_id, rid), tool, args))
            await runtime.register()
            backend = SingleContextBackend(repo=repo, case_id=case_id, run_id=run.run_id, settings=settings,
                control=control, checkpoint=checkpoint, runtime=runtime, trajectory=trajectory,
                officer=officer, reviewers=reviewers)
            control.usage_checkpoint = backend.checkpoint_usage
            operation = asyncio.create_task(run_workflow(str(REPO / "flows/loan_review.py"),
                args=workflow_args(case_id), backend=backend, strict=True,
                cap=1,
                budget=BudgetLedger(total=settings.token_budget), run_id=run.run_id))
            failure = asyncio.create_task(control.failed.wait())
            try:
                done, _ = await asyncio.wait({operation, failure}, return_when=asyncio.FIRST_COMPLETED)
                if failure in done:
                    raise RuntimeError(control.reason)
                value = await operation
                if backend.cleanup_failed:
                    raise RuntimeError("单上下文基线 节点资源回收失败")
                durable_status, message = _durable_result(repo, case_id, value)
                status = cast(Literal["completed", "awaiting_human", "failed"], durable_status)
                message = message.replace("Flow", "单上下文基线")
                (trajectory.path.parent / "single_context_result.json").write_text(json.dumps({
                    "phase_completed": value.get("report") is not None,
                    "verifier_executed": False, "challenger_executed": False,
                    "role_execution": "single_context",
                    "shared_model_context": True,
                    "case_id": case_id, "run_id": run.run_id,
                }, ensure_ascii=False, indent=2), encoding="utf-8")
            finally:
                operation.cancel()
                failure.cancel()
                await asyncio.gather(operation, failure, return_exceptions=True)
    except HumanRequired:
        status, message = "awaiting_human", "单上下文基线 等待逐次人工确认，未执行被拒或尚未确认的操作。"
    except TimeoutError:
        status, message = "failed", "单上下文基线 达到时限，已停止并撤销本次凭据。"
    except Exception:
        if backend is not None and backend.awaiting_human and not control.failed.is_set():
            status, message = "awaiting_human", "单上下文基线 等待人工确认；未执行被拒或尚未确认的操作。"
        else:
            status, message = "failed", control.reason or "单上下文基线 SDK/MCP 或结果校验失败；未降级为脚本成功。"
    finally:
        control.closed = True
        try:
            if backend is not None:
                await backend.aclose()
                if backend.cleanup_failed or control.failed.is_set():
                    status, message = "failed", control.reason or "单上下文资源回收失败"
            if runtime is not None:
                async with asyncio.timeout(10):
                    await runtime.close()
        except Exception:
            status, message = "failed", "单上下文基线 连接回收失败，本次凭据仍将撤销。"
        finally:
            reset_task_openjiuwen_home(home)
            reviewers.clear()
            if owns:
                revoke_agent_tokens(repo, run.run_id)
                total_in, total_out = checkpoint.totals()
                try:
                    finish_agent_run(repo, run.run_id, error=message if status == "failed" else None,
                        input_tokens=control.tokens_in - control.reported_in,
                        output_tokens=control.tokens_out - control.reported_out)
                except ValueError:
                    status, message = "failed", "单上下文基线 已停止，但服务端审核覆盖或报告验证未通过。"
            tokens.clear()
    result = RunResult(status, case_id, run.run_id, message, total_in, total_out,
                       time.monotonic() - start, str(trajectory.path) if trajectory else None,
                       total_in + total_out > 0, "single_context")
    if trajectory is not None:
        trajectory.write("run_finished", {"status": status})
        (trajectory.path.parent / "result.json").write_text(
            json.dumps(asdict(result), ensure_ascii=False, indent=2), encoding="utf-8")
    return result
