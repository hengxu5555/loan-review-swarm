"""Real SwarmFlow backend; one case/run, six grants, temporary guarded agents.

The alternate flow has no verifier/challenger nodes and only exports a draft.
It never substitutes scripted business results for a model call. Human decisions
come from an Officer's optional typed ``adjudicate`` method; ordinary chat is not
parsed into an authorization. Offline substitutes test wiring, not model quality.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import time
from contextvars import ContextVar
from dataclasses import asdict
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, validators
from openjiuwen.agent_teams.workflow.engine.backends.base import AgentBackend, AgentResult
from pydantic import ValidationError

from loanreview.harness.budget import BudgetCheckpoint
from loanreview.harness.observability import tool_metadata
from loanreview.harness.officer import Officer
from loanreview.harness.roles import REPO, build_prompt, load_all, load_task_graph
from loanreview.harness.run_case import RunResult, _human_pending, _interaction, _preflight, _resume_input, configured
from loanreview.harness.settings import Settings
from loanreview.harness.single import build_single_spec
from loanreview.harness.trajectory import Trajectory
from loanreview.harness.transport import RoleTransport
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.confirmations import issue_tool_confirmation, snapshot_tool_confirmation
from loanreview.rules import registry
from loanreview.semantic import run_semantic  # noqa: F401 -- registers the five semantic check specifications
from loanreview.store.agent_store import (
    begin_agent_run,
    finish_agent_run,
    issue_agent_tokens,
    open_agent_case,
    revoke_agent_tokens,
)
from loanreview.store.repository import Repository
from loanreview.swarm.control import RunControl

_NODE: ContextVar[str] = ContextVar("loanreview_flow_node", default="")
_StrictValidator = validators.extend(Draft202012Validator, type_checker=(
    Draft202012Validator.TYPE_CHECKER.redefine("integer", lambda checker, value: type(value) is int)
))


class HumanRequired(RuntimeError):
    """A real ASK requires a person; never continue into the protected tool."""


class FlowControl(RunControl):
    def __init__(self, budget: int):
        super().__init__(budget)
        self.node_tokens: dict[str, int] = {}

    def add_usage(self, usage: Any) -> None:
        before = self.tokens_in + self.tokens_out
        super().add_usage(usage)
        key = _NODE.get()
        self.node_tokens[key] = self.node_tokens.get(key, 0) + self.tokens_in + self.tokens_out - before


def workflow_args(case_id: str) -> dict[str, Any]:
    tasks = load_task_graph()
    owners = {task["assignee"]: task["task_id"] for task in tasks if task["task_id"] != "cond_close"}
    return {
        "case_id": case_id,
        "tasks": {task["task_id"]: task["content"].replace("<case_id>", case_id) for task in tasks},
        "role_prompts": {key: build_prompt(card, inline_skill=True) for key, card in load_all().items()},
        "task_roles": {task["task_id"]: task["assignee"] for task in tasks},
        "check_tasks": {cid: "cond_close" if cid == "C-APR-002" else owners[spec.owner_role]
                        for cid, spec in registry.all_specs().items()},
    }


def node_prompts(role: str, prompt: str) -> tuple[str, str]:
    """Keep the canonical method once, without touching quotes or human replies."""
    canonical = build_prompt(load_all()[role], inline_skill=True)
    # The portable workflow includes the persona for standalone backends.
    # DeepAgent already receives it as its system prompt. Only remove an
    # exact trusted prefix, never replace a matching substring in evidence.
    query = prompt.removeprefix(canonical + "\n\n")
    system = canonical + (
        "\n本次为 SwarmFlow 节点。编排器负责任务分配与交付，无团队工具。仅执行本节点任务，"
        "业务结果必须经授权工具保存。不得代替人工审批，缺少依赖或补录时如实报告阻塞。"
        "按节点指定的 JSON 格式回复，步骤结果的 summary 使用 P2。"
    )
    return system, query


def _schema(schema: dict | None) -> dict:
    if not isinstance(schema, dict):
        raise ValueError("Flow 节点必须声明结构化结果")
    hardened = copy.deepcopy(schema)

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            if value.get("type") == "object":
                value["additionalProperties"] = False
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(hardened)
    _StrictValidator.check_schema(hardened)
    return hardened


def _validate(value: Any, schema: dict) -> dict:
    _StrictValidator(schema).validate(value)
    if not isinstance(value, dict):
        raise ValueError("Flow 结果必须为对象")
    return value


def _parse(text: str, schema: dict) -> dict:
    if len(text) > 200_000:
        raise ValueError("Flow 结果超过上限")

    def pairs(values: list[tuple[str, Any]]) -> dict:
        result = {}
        for key, value in values:
            if key in result:
                raise ValueError("结果含重复 JSON 属性")
            result[key] = value
        return result

    def invalid(value: str) -> None:
        raise ValueError("结果包含非 JSON 数值")

    return _validate(json.loads(text, object_pairs_hook=pairs, parse_constant=invalid), schema)


class FlowBackend(AgentBackend):
    """The fixed SDK backend contract, with no arbitrary worker/role selection."""

    def __init__(self, *, repo: Repository, case_id: str, run_id: str, settings: Settings,
                 control: FlowControl, checkpoint: BudgetCheckpoint, runtime: RoleTransport,
                 trajectory: Trajectory, officer: Officer | None, reviewers: dict[str, str]):
        super().__init__()
        self.repo, self.case_id, self.run_id, self.settings = repo, case_id, run_id, settings
        self.control, self.checkpoint, self.runtime = control, checkpoint, runtime
        self.trajectory, self.officer, self.reviewers = trajectory, officer, reviewers
        self.roles = {task["task_id"]: task["assignee"] for task in load_task_graph()}
        self.roles.update({f"refresh_{key}": role for key, role in list(self.roles.items()) if key != "docs"})
        self.roles.update(dict.fromkeys(("pending", "record_decisions", "report"), "chief_reviewer"))
        self.humans: set[str] = set()
        self.human_turns: set[str] = set()
        self.used_interactions: set[str] = set()
        self.calls: set[str] = set()
        self.cleanup_failed = False
        self.awaiting_human = False
        self._charged = 0
        self._closed = False

    def checkpoint_usage(self) -> None:
        # One lock covers concurrent agent, judge and VLM accounting. Ledger
        # deltas are cumulative DB usage, never a per-node concurrent difference.
        with self.checkpoint.lock:
            self.checkpoint()
            total = sum(self.checkpoint.totals())
            delta = max(0, total - self._charged)
            self._charged = total
            self.budget.add(delta)
            if self.workflow_budget is not None and self.workflow_budget is not self.budget:
                self.workflow_budget.add(delta)
        if self.control.closed or self.control.failed.is_set() or self._closed:
            raise RuntimeError(self.control.reason or "Flow 已关闭")

    def _pending(self) -> tuple[list[str], str]:
        from loanreview.mcp_server.agent_service import AgentReviewService

        # Fail if the model skipped fields/checks or is describing an old run.
        AgentReviewService(self.repo)._ensure_current(self.case_id)
        pending = _human_pending(self.repo, self.case_id)
        ids = ["F" + item["finding_id"][:8] for item in pending]
        if len(ids) != len(set(ids)):
            raise ValueError("待办短号冲突")
        source = {"facts": self.repo.facts(self.case_id).model_dump(mode="json"),
                  "findings": [item.model_dump(mode="json") for item in self.repo.findings(self.case_id)],
                  "pending": pending}
        digest = hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        return ids, digest

    async def _confirm(self, chunk: Any, role: str) -> Any:
        if self.officer is None:
            raise HumanRequired("Flow 等待逐次人工确认")
        if role != "chief_reviewer":
            raise ValueError("非主审节点不得发起 ASK")
        request = _interaction(chunk)
        if request.interaction_id in self.used_interactions:
            raise ValueError("重复人工确认交互")
        self.used_interactions.add(request.interaction_id)
        response = await self.officer.confirm(request)
        if (response.interaction_id != request.interaction_id or type(response.approved) is not bool
                or not response.reviewer.strip()):
            raise ValueError("人工确认未对应当前交互")
        self.trajectory.write("human_response", {"interaction_id": request.interaction_id,
            "tool_call_id": request.tool_call_id, "approved": response.approved,
            **tool_metadata(request.tool_name, request.arguments)})
        if not response.approved:
            # Stop immediately: a rejected call cannot be retried in a fresh worker.
            raise HumanRequired("审核员拒绝本次操作，Flow 已停止")
        self.reviewers[request.tool_call_id] = response.reviewer
        return _resume_input(request, response)

    async def run(self, prompt: str, opts: dict, schema_json: dict | None,
                  *, call_key: str | None = None) -> AgentResult:
        self.checkpoint_usage()
        label = opts.get("label")
        node_key = f"{label}:{call_key}"
        if label not in self.roles or not call_key or node_key in self.calls:
            raise ValueError("Flow 节点未授权或已执行")
        self.calls.add(node_key)
        role = self.roles[label]
        schema = _schema(schema_json)
        if self.settings.flow_segment_documents:
            from loanreview.harness.segmented import reusable_checks, task_hint
            from loanreview.mcp_server.agent_service import AgentReviewService

            if label == "docs":
                return await self._documents(call_key, schema)
            checks = workflow_args(self.case_id)["check_tasks"]
            prompt += "\n" + task_hint(label, checks)
            if label in checks.values() and self.repo.findings(self.case_id):
                service = AgentReviewService(self.repo)
                facts = service._ready(self.case_id, [])
                reuse = reusable_checks(label, checks, service._stale(self.case_id, facts))
                if reuse:
                    # Validate the condition receipt too, including on a resumed cond node.
                    service._ready(self.case_id, reuse + (["C-DOC-002"] if label == "cond" else []))
                    self.trajectory.write("flow_checks_reused", {"member_name": role, "task_id": label,
                                                                  "check_ids": reuse})
                    result = {"task_id": label, "status": "completed",
                              "summary": f"沿用本案已核验且依赖未变的检查回执 {', '.join(reuse)}，保留待人工项。"}
                    return AgentResult(structured=_validate(result, schema), tokens=0)
            if label == "pending":
                ids, _ = self._pending()
                prompt += ("\n本案服务端当前待核验结论短号为 " + json.dumps(ids)
                           + "。请以 report_draft 和 findings_list 回执核对，items 仅填这些短号，大小写严格一致。"
                           "不附加其他字段，只输出 items 和 message 两个属性。")
        return await self._invoke_node(prompt, role, label, schema, node_key, call_key)

    async def _documents(self, key: str, schema: dict) -> AgentResult:
        from loanreview.docs.service import DocFieldService
        from loanreview.harness.segmented import documents, outstanding, run_documents

        service = DocFieldService(self.repo)
        physical = {k: v.pages for k, v in documents(service, self.case_id).items() if v.source_doc_id is None}
        spent = 0

        async def execute(short: str, instruction: str, attempt: int) -> dict:
            nonlocal spent
            self.checkpoint_usage()
            identity = f"{key}:{short}:{attempt}"
            self.trajectory.write("document_started", {"doc_id": short, "member_name": "doc_clerk",
                                                        "react_iteration": attempt})
            reply = await self._invoke_node(instruction, self.roles["docs"], "docs", schema,
                                            f"docs:{identity}", identity)
            spent += int(reply.tokens or 0)
            return reply.structured

        output = await run_documents(self.case_id, physical,
                                     lambda short: outstanding(service, self.case_id, short), execute)
        return AgentResult(structured=_validate(output, schema), tokens=spent)

    async def _invoke_node(self, prompt: str, role: str, label: str, schema: dict,
                           node_key: str, call_key: str) -> AgentResult:
        from openjiuwen.core.session.agent import create_agent_session

        node_token = _NODE.set(node_key)
        suffix = hashlib.sha256(call_key.encode()).hexdigest()[:20]
        agent = session = None
        self.trajectory.write("flow_node_started", {"task_id": label, "member_name": role})
        try:
            spec, context = build_single_spec(role, self.settings, self.run_id, self.control,
                                              self.runtime, self.trajectory)
            spec.system_prompt, prompt = node_prompts(role, prompt)
            # Distinct SDK session/card identities, same canonical role and MCP grant.
            spec.card = spec.card.model_copy(update={"id": f"{self.run_id}:{role}:{suffix}"})
            agent = spec.build(context)
            session = create_agent_session(session_id=f"{self.run_id}:{suffix}", card=agent.card)
            query: Any = {"query": prompt + "\n最终答复只输出一个符合下列 schema 的 JSON 对象；"
                          "不得用文字替代工具保存结果，不要使用 Markdown 代码围栏。\n"
                          + json.dumps(schema, ensure_ascii=False)}
            await session.pre_run(inputs=query)
            for _ in range(load_all()[role].max_iterations):
                terminal: str | None = None
                resume = None
                async for chunk in agent.stream(query, session=session):
                    self.trajectory.chunk(chunk)
                    kind = chunk.get("type") if isinstance(chunk, dict) else getattr(chunk, "type", None)
                    payload = chunk.get("payload") if isinstance(chunk, dict) else getattr(chunk, "payload", None)
                    if kind == "__interaction__":
                        if resume is not None:
                            raise ValueError("同轮存在多个未恢复 ASK")
                        resume = await self._confirm(chunk, role)
                    elif kind == "answer" and isinstance(payload, dict):
                        answer = payload.get("output", payload.get("content"))
                        if isinstance(answer, str):
                            terminal = answer
                self.checkpoint_usage()
                if resume is not None:
                    query = resume
                    continue
                if terminal is None:
                    raise ValueError("DeepAgent 缺少最终结构化答复")
                value = _parse(terminal, schema)
                if label == "pending":
                    ids, _ = self._pending()
                    if len(value.get("items", [])) != len(ids) or set(value.get("items", [])) != set(ids):
                        raise ValueError("模型待办清单与数据库当前待办不一致")
                self.trajectory.write("flow_node_finished", {"task_id": label, "member_name": role,
                    "ok": "task_id" not in value or value["task_id"] == label.removeprefix("refresh_"),
                    "status": value.get("status", "completed")})
                return AgentResult(structured=value, tokens=self.control.node_tokens.get(node_key, 0))
            raise ValueError("Flow 节点超过交互轮数上限")
        except HumanRequired:
            self.awaiting_human = True
            return AgentResult(skipped=True)
        except Exception as exc:
            self.trajectory.write("flow_node_error", {"task_id": label, "member_name": role,
                                                      "code": type(exc).__name__})
            raise
        finally:
            for cleanup in (agent.cleanup_task_resources if agent is not None else None,
                            session.post_run if session is not None else None):
                if cleanup is not None:
                    try:
                        async with asyncio.timeout(10):
                            await cleanup()
                    except Exception:
                        self.cleanup_failed = True
                        self.control.fail("Flow 节点资源回收失败")
            _NODE.reset(node_token)

    async def open_session(self, *, kind: str, instructions: str | None, opts: dict,
                           fork_data: dict | None = None, member_name: str | None = None) -> str:
        if kind != "human" or fork_data is not None or self.humans or self._closed:
            raise ValueError("Flow 只允许独立人工会话")
        sid = f"{self.run_id}:human"
        self.humans.add(sid)
        return sid

    async def send_turn(self, session_id: str, prompt: str, opts: dict, schema_json: dict | None,
                        *, history=(), correlation_id: str | None = None) -> AgentResult:
        self.checkpoint_usage()
        if session_id not in self.humans:
            raise ValueError("人工会话不存在")
        turn_key = correlation_id or session_id
        if turn_key in self.human_turns:
            raise ValueError("不得重问同一人工裁决回合")
        self.human_turns.add(turn_key)
        method = getattr(self.officer, "adjudicate", None)
        if not callable(method):
            return AgentResult(skipped=True)
        ids, snapshot = self._pending()
        self.trajectory.write("human_message", {"protocol": "P5", "p5_item_ids": ids,
                                                "interaction_id": correlation_id or session_id})
        answer = await method({"case_id": self.case_id, "run_id": self.run_id,
                               "pending": _human_pending(self.repo, self.case_id)})
        if answer is None:
            return AgentResult(skipped=True)
        if self._pending() != (ids, snapshot):
            return AgentResult(skipped=True)
        value = _validate(answer, _schema(schema_json))
        decisions = value.get("decisions", [])
        if (len(decisions) != len(ids) or {item["finding"] for item in decisions} != set(ids)
                or any(not item["comment"].strip() for item in decisions)):
            raise ValueError("人工裁决未逐项对应当前待办")
        return AgentResult(structured=value)

    async def close_session(self, session_id: str) -> None:
        self.humans.discard(session_id)

    async def aclose(self) -> None:
        self.humans.clear()
        self._closed = True


def _durable_result(repo: Repository, case_id: str, value: Any) -> tuple[str, str]:
    from loanreview.mcp_server.agent_service import AgentReviewService

    AgentReviewService(repo)._ensure_current(case_id)
    report = repo.report(case_id)
    state = repo.detail(case_id).case.status
    if not isinstance(value, dict) or value.get("case_id") != case_id:
        raise ValueError("Flow 缺少本案结果")
    if value.get("report") is not None:
        # Fixed output paths only. Never open a path supplied by the model.
        directory = repo.settings.var_dir / "reports"
        markdown = directory / f"{case_id}.md"
        html = directory / f"{case_id}.html"
        if (not markdown.is_file() or markdown.is_symlink() or not html.is_file() or html.is_symlink()
                or markdown.read_text(encoding="utf-8") != report.markdown):
            raise ValueError("尚无与当前草稿一致的真实导出文件")
    elif value.get("status") != "awaiting_human":
        raise ValueError("Flow 缺少真实报告阶段")
    if state == "decided":
        return "completed", "Flow 已结束，服务端报告已由人工确认定稿。"
    if state in {"drafted", "awaiting_human"}:
        return "awaiting_human", "Flow 已形成审核草稿；尚待人工裁决或最终定稿确认。"
    raise ValueError("Flow 结束但服务端无当前报告")


async def run_flow(case_dir: Path, *, repo: Repository, out_dir: Path,
                   settings: Settings | None = None, officer: Officer | None = None) -> RunResult:
    try:
        settings = settings or Settings()
    except ValidationError:
        return RunResult("not_configured", message="Flow 未运行：模型尚未配置完整。", scope="flow")
    if not configured(settings):
        return RunResult("not_configured", message="Flow 未运行：模型或预算配置无效。", scope="flow")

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
    status, message = "failed", "Flow 未完成"
    total_in = total_out = 0
    home_path = settings.openjiuwen_home / run.run_id
    home = set_task_openjiuwen_home(str(home_path.resolve()))

    def issue(rid: str, role: str, tool: str, args: dict, call_id: str, snapshot: str) -> str:
        if rid != run.run_id or role != "chief_reviewer" or call_id not in reviewers:
            raise ValueError("缺少本案对应工具调用的真实确认")
        return issue_tool_confirmation(repo, AgentPrincipal(role, case_id, rid), tool, args,
                                       call_id, reviewers.pop(call_id), snapshot)

    try:
        async with asyncio.timeout(settings.case_timeout_s):
            tokens = issue_agent_tokens(repo, run.run_id)
            owns = True
            home_path.mkdir(parents=True, exist_ok=True, mode=0o700)
            trajectory = Trajectory(out_dir / run.run_id / "trajectory.jsonl", [
                settings.main.api_key.get_secret_value(), settings.reader.api_key.get_secret_value(), *tokens.values()])
            trajectory.write("flow_started", {"status": "no_verifier_or_challenger"})
            runtime = RoleTransport(run.run_id, settings, tokens, issuer=issue,
                snapshotter=lambda rid, role, tool, args: snapshot_tool_confirmation(
                    repo, AgentPrincipal(role, case_id, rid), tool, args))
            await _preflight(settings, case_id, tokens)
            await runtime.register()
            backend = FlowBackend(repo=repo, case_id=case_id, run_id=run.run_id, settings=settings,
                control=control, checkpoint=checkpoint, runtime=runtime, trajectory=trajectory,
                officer=officer, reviewers=reviewers)
            control.usage_checkpoint = backend.checkpoint_usage
            operation = asyncio.create_task(run_workflow(str(REPO / "flows/loan_review.py"),
                args=workflow_args(case_id), backend=backend, strict=True,
                cap=1 if settings.flow_sequential_roles else 3,
                budget=BudgetLedger(total=settings.token_budget), run_id=run.run_id))
            failure = asyncio.create_task(control.failed.wait())
            try:
                done, _ = await asyncio.wait({operation, failure}, return_when=asyncio.FIRST_COMPLETED)
                if failure in done:
                    raise RuntimeError(control.reason)
                value = await operation
                if backend.cleanup_failed:
                    raise RuntimeError("Flow 节点资源回收失败")
                status, message = _durable_result(repo, case_id, value)
                (trajectory.path.parent / "flow_result.json").write_text(json.dumps({
                    "phase_completed": value.get("report") is not None,
                    "verifier_executed": False, "challenger_executed": False,
                    "role_execution": "sequential" if settings.flow_sequential_roles else "parallel",
                    "shared_model_context": False,
                    "case_id": case_id, "run_id": run.run_id,
                }, ensure_ascii=False, indent=2), encoding="utf-8")
            finally:
                operation.cancel()
                failure.cancel()
                await asyncio.gather(operation, failure, return_exceptions=True)
    except HumanRequired:
        status, message = "awaiting_human", "Flow 等待逐次人工确认，未执行被拒或尚未确认的操作。"
    except TimeoutError:
        status, message = "failed", "Flow 达到时限，已停止并撤销本次凭据。"
    except Exception:
        if backend is not None and backend.awaiting_human and not control.failed.is_set():
            status, message = "awaiting_human", "Flow 等待人工确认；未执行被拒或尚未确认的操作。"
        else:
            status, message = "failed", control.reason or "Flow SDK/MCP 或结果校验失败；未降级为脚本成功。"
    finally:
        control.closed = True
        try:
            if backend is not None:
                await backend.aclose()
            if runtime is not None:
                async with asyncio.timeout(10):
                    await runtime.close()
        except Exception:
            status, message = "failed", "Flow 连接回收失败，本次凭据仍将撤销。"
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
                    status, message = "failed", "Flow 已停止，但服务端审核覆盖或报告验证未通过。"
            tokens.clear()
    result = RunResult(status, case_id, run.run_id, message, total_in, total_out,
                       time.monotonic() - start, str(trajectory.path) if trajectory else None,
                       total_in + total_out > 0, "flow")
    if trajectory is not None:
        trajectory.write("run_finished", {"status": status})
        (trajectory.path.parent / "result.json").write_text(
            json.dumps(asdict(result), ensure_ascii=False, indent=2), encoding="utf-8")
    return result
