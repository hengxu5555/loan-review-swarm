"""L3: a real isolated DeepAgent with one role capability and no team tools."""

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from loanreview.harness.officer import Officer
from loanreview.harness.roles import build_prompt, load_all, load_role, load_task_graph
from loanreview.harness.run_case import RunResult, _interaction, _preflight, _resume_input, configured
from loanreview.harness.settings import Settings
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.confirmations import issue_tool_confirmation, snapshot_tool_confirmation
from loanreview.store.agent_store import begin_agent_run, issue_agent_tokens, open_agent_case, revoke_agent_tokens
from loanreview.store.db import transaction
from loanreview.store.models import RunRow
from loanreview.store.repository import Repository, now
from loanreview.swarm.control import RunControl


def build_single_spec(role: str, settings: Settings, run_id: str, control: RunControl,
                      runtime: Any, trajectory: Any) -> tuple[Any, Any]:
    from openjiuwen.core.single_agent.schema.agent_card import AgentCard
    from openjiuwen.harness.schema.build_context import BuildContext
    from openjiuwen.harness.schema.deep_agent_spec import register_rail_provider

    from loanreview.harness.guard import register_guard
    from loanreview.harness.team_spec import _confirmation_factory, member_agent_spec

    register_guard()
    register_rail_provider("loanreview.confirm_interrupt", _confirmation_factory)
    card = load_role(role)
    spec = member_agent_spec(card, settings, run_id=run_id)
    spec.card = AgentCard(id=f"{run_id}:{role}", name=role, description=card.desc)
    spec.system_prompt = build_prompt(card, inline_skill=True) + (
        "\n本次为单角色评测，没有团队工具；只完成提供的任务卡，通过业务工具保存结果，最后汇报。"
    )
    spec.enable_task_loop = False
    # Single/Flow execute one bounded ReAct invocation; no outer task loop.
    spec.rails = [rail for rail in spec.rails if rail.type != "loanreview.task_completion"]
    spec.auto_create_workspace = False
    spec.enable_read_image_multimodal = False
    context = BuildContext(member_name=role, role=card.role_type, extras={
        "loanreview_role_cards": load_all(), "loanreview_control": control,
        "loanreview_task_graph": load_task_graph(), "loanreview_confirmation": runtime.confirmation,
        "loanreview_trajectory": trajectory, "loanreview_single_mode": True,
    })
    return spec, context


async def run_member(
    role_id: str, task_card: str, case_dir: Path, *, repo: Repository, settings: Settings,
    out_dir: Path, officer: Officer | None = None, seed: dict[str, Any] | None = None,
) -> RunResult:
    card = load_role(role_id)
    if not configured(settings):
        return RunResult("not_configured", message="单角色未运行：尚未完整配置模型。", scope="single")
    if not task_card.strip() or len(task_card) > 12000:
        raise ValueError("任务卡为空或超过本地评测上限")
    if role_id == "doc_clerk" and seed is not None:
        raise ValueError("录入员评测不得预置标注字段")

    from openjiuwen.agent_teams.paths import reset_task_openjiuwen_home, set_task_openjiuwen_home
    from openjiuwen.core.session.agent import create_agent_session

    from loanreview.harness.observability import tool_metadata
    from loanreview.harness.seed import seed_case
    from loanreview.harness.trajectory import Trajectory
    from loanreview.harness.transport import RoleTransport

    case_id = open_agent_case(repo, case_dir)
    run = begin_agent_run(repo, case_id)
    control = RunControl(settings.token_budget)
    from loanreview.harness.budget import BudgetCheckpoint

    budget = BudgetCheckpoint(repo, run.run_id, control)
    control.usage_checkpoint = budget
    start = time.monotonic()
    runtime = agent = session = trajectory = None
    owns = False
    tokens: dict[str, str] = {}
    reviewers: dict[str, str] = {}
    status, message = "failed", "单角色尚未完成"
    home = settings.openjiuwen_home / run.run_id
    home_token = set_task_openjiuwen_home(str(home.resolve()))

    def issue(rid: str, role: str, tool: str, args: dict, call_id: str, snapshot: str) -> str:
        if rid != run.run_id or role != role_id or call_id not in reviewers:
            raise ValueError("没有本次单角色的真实确认回复")
        return issue_tool_confirmation(repo, AgentPrincipal(role, case_id, rid), tool, args,
                                       call_id, reviewers.pop(call_id), snapshot)

    try:
        async with asyncio.timeout(settings.case_timeout_s):
            tokens = issue_agent_tokens(repo, run.run_id)
            owns = True
            if seed is not None:
                seed_case(repo, case_id, seed)
            home.mkdir(parents=True, exist_ok=True, mode=0o700)
            trajectory = Trajectory(out_dir / run.run_id / "trajectory.jsonl", [
                settings.main.api_key.get_secret_value(), settings.reader.api_key.get_secret_value(), *tokens.values()])
            trajectory.write("single_started", {"member_name": role_id, "synthetic_seed": seed is not None})
            runtime = RoleTransport(run.run_id, settings, tokens, issuer=issue,
                snapshotter=lambda rid, role, tool, args: snapshot_tool_confirmation(
                    repo, AgentPrincipal(role, case_id, rid), tool, args))
            await _preflight(settings, case_id, {role_id: tokens[role_id]})
            await runtime.register()
            spec, context = build_single_spec(role_id, settings, run.run_id, control, runtime, trajectory)
            agent = spec.build(context)
            session = create_agent_session(session_id=run.run_id, card=agent.card)
            query: Any = {"query": f"当前案件 {case_id}。\n{task_card}"}
            await session.pre_run(inputs=query)
            async def consume():
                nonlocal status, message, query
                for _ in range(card.max_iterations):
                    resume = None
                    async for chunk in agent.stream(query, session=session):
                        trajectory.chunk(chunk)
                        kind = chunk.get("type") if isinstance(chunk, dict) else getattr(chunk, "type", "")
                        if str(kind) == "__interaction__":
                            if officer is None:
                                status, message = "awaiting_human", "单角色等待人工，未配置审核员适配器。"
                                break
                            request = _interaction(chunk)
                            response = await officer.confirm(request)
                            if (response.interaction_id != request.interaction_id
                                    or type(response.approved) is not bool or not response.reviewer.strip()):
                                raise ValueError("人工回复未绑定本次单角色交互")
                            if response.approved:
                                reviewers[request.tool_call_id] = response.reviewer
                            resume = _resume_input(request, response)
                            trajectory.write("human_response", {"interaction_id": request.interaction_id,
                                "tool_call_id": request.tool_call_id, "approved": response.approved,
                                **tool_metadata(request.tool_name, request.arguments)})
                    if control.failed.is_set():
                        raise ValueError(control.reason)
                    if status == "awaiting_human":
                        break
                    if resume is not None:
                        query = resume
                        continue
                    if role_id == "chief_reviewer" and officer is not None:
                        reply = await officer.reply({"case_id": case_id, "run_id": run.run_id})
                        if reply:
                            query = {"query": reply}
                            continue
                    status, message = "completed", "单角色 SDK 已结束；业务正确性由独立评分器判定。"
                    break
                else:
                    raise ValueError("单角色交互轮数超过上限")
            consuming = asyncio.create_task(consume())
            failing = asyncio.create_task(control.failed.wait())
            try:
                done, _ = await asyncio.wait({consuming, failing}, return_when=asyncio.FIRST_COMPLETED)
                if failing in done:
                    raise ValueError(control.reason)
                await consuming
            finally:
                consuming.cancel()
                failing.cancel()
                await asyncio.gather(consuming, failing, return_exceptions=True)
    except TimeoutError:
        status, message = "failed", "单角色达到运行时限，已停止。"
    except Exception:
        status, message = "failed", control.reason or "单角色 SDK/MCP 执行失败，未降级为脚本成功。"
    finally:
        control.closed = True
        try:
            for cleanup in (agent.cleanup_task_resources if agent is not None else None,
                            session.post_run if session is not None else None):
                if cleanup is not None:
                    try:
                        async with asyncio.timeout(10):
                            await cleanup()
                    except Exception:
                        status, message = "failed", "单角色资源回收失败；本次授权仍会撤销。"
        finally:
            try:
                if runtime is not None:
                    try:
                        async with asyncio.timeout(10):
                            await runtime.close()
                    except Exception:
                        status, message = "failed", "单角色连接回收失败；本次授权仍会撤销。"
            finally:
                reset_task_openjiuwen_home(home_token)
                if owns:
                    revoke_agent_tokens(repo, run.run_id)
                    total_in, total_out = budget.totals()
                    with transaction(repo.engine) as db:
                        row = db.get(RunRow, run.run_id)
                        row.status = "failed" if status == "failed" else "completed"
                        row.ended_at = now()
                        row.error = message if status == "failed" else None
                        row.tokens_in += control.tokens_in - control.reported_in
                        row.tokens_out += control.tokens_out - control.reported_out
                        db.add(row)
                else:
                    total_in, total_out = 0, 0
                tokens.clear()
    result = RunResult(status, case_id, run.run_id, message, total_in, total_out,
                      time.monotonic() - start, str(trajectory.path) if trajectory else None,
                      total_in + total_out > 0, "single")
    if trajectory is not None:
        trajectory.write("run_finished", {"status": status})
        from dataclasses import asdict
        (trajectory.path.parent / "result.json").write_text(json.dumps(asdict(result), ensure_ascii=False, indent=2))
    return result
