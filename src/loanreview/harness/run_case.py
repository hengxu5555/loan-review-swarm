"""ORC-R4/R5: actual SDK entry, with explicit human resume and bounded cleanup.

Requires the lr MCP HTTP service against the same Repository database. No local
pipeline fallback is counted as an agent run. Offline tests mock SDK execution
explicitly; they do not establish model-backed end-to-end success.
"""

import asyncio
import json
import time
from contextlib import aclosing
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from fastmcp import Client
from pydantic import ValidationError

from loanreview.harness.observability import tool_metadata
from loanreview.harness.officer import HumanResponse, Interaction, Officer
from loanreview.harness.settings import Settings
from loanreview.harness.trajectory import Trajectory
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.confirmations import issue_tool_confirmation, snapshot_tool_confirmation
from loanreview.store.agent_store import begin_agent_run, issue_agent_tokens, open_agent_case, revoke_agent_tokens
from loanreview.store.repository import Repository
from loanreview.swarm.control import RunControl


@dataclass(frozen=True)
class RunResult:
    status: Literal["not_configured", "completed", "awaiting_human", "failed"]
    case_id: str | None = None
    run_id: str | None = None
    message: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    latency_s: float = 0
    trajectory: str | None = None
    model_executed: bool = False
    scope: Literal["team", "single", "flow", "single_context"] = "team"


def configured(settings: Settings) -> bool:
    return (
        settings.token_budget > 0
        and 0 < settings.case_timeout_s <= 900
        and all(
            bool(
                alias.api_key.get_secret_value().strip()
                and alias.model.strip()
                and urlparse(alias.api_base).scheme in {"http", "https"}
                and urlparse(alias.api_base).netloc
            )
            for alias in (settings.main, settings.reader)
        )
    )


async def _preflight(settings: Settings, case_id: str, tokens: dict[str, str]) -> None:
    for role, token in tokens.items():
        async with Client(settings.mcp_url(role), auth=token, timeout=10) as client:
            result = await client.call_tool("case_overview", {"case_id": case_id})
            if not isinstance(result.data, dict) or result.data.get("ok") is not True:
                raise RuntimeError("MCP 角色身份核验失败")


def _interaction(chunk: Any) -> Interaction:
    payload: Any = chunk.get("payload") if isinstance(chunk, dict) else getattr(chunk, "payload", None)
    if hasattr(payload, "model_dump"):
        payload = payload.model_dump(mode="json")
    if not isinstance(payload, dict):
        raise ValueError("SDK 交互缺少结构化内容")
    value = payload.get("value")
    if not isinstance(value, dict):
        raise ValueError("SDK 交互缺少工具上下文")
    args = value.get("tool_args")
    if isinstance(args, str):
        args = json.loads(args)
    interrupt_id = value.get("interrupt_id")
    if interrupt_id is not None and (not isinstance(interrupt_id, str) or not interrupt_id):
        raise ValueError("SDK 中断编号无效")
    iid, call_id, name = interrupt_id or payload.get("id"), value.get("tool_call_id"), value.get("tool_name")
    if (
        not isinstance(iid, str)
        or not iid
        or not isinstance(call_id, str)
        or not call_id
        or name not in {"mcp_lr_decision_record", "mcp_lr_policy_activate", "mcp_lr_report_finalize"}
        or not isinstance(args, dict)
    ):
        raise ValueError("SDK 确认不包含明确交互编号和 ASK 工具调用")
    return Interaction(iid, call_id, name, args, interrupt_id)


def _resume_input(request: Interaction, response: HumanResponse) -> Any:
    from openjiuwen.core.session.interaction.interactive_input import InteractiveInput

    resume = InteractiveInput()
    answer = {"approved": response.approved, "feedback": response.feedback}
    if request.interrupt_id is not None:
        resume.answer(request.interrupt_id, answer)
    else:
        resume.update(request.interaction_id, answer)
    return resume


def _human_pending(repo: Repository, case_id: str) -> list[dict[str, str]]:
    from sqlmodel import Session

    with Session(repo.engine) as session:
        queued = {(row.check_id, row.subject_key) for row in repo._pending(session, case_id)}
    return [{"finding_id": item.finding_id, "check_id": item.check_id, "title": item.title}
            for item in repo.findings(case_id)
            if item.status.value == "needs_human" or (item.check_id, item.subject_key) in queued]


def _web_draft_ready(repo: Repository, principal: AgentPrincipal, officer: Officer | None) -> bool:
    """Only an opted-in host can take over a current, durable complete draft.

    This is checked at an SDK idle/ASK boundary, never as timeout recovery.
    Final run closure repeats the service validation after SDK cleanup.
    """
    if getattr(officer, "handoff_complete_draft", False) is not True:
        return False
    from loanreview.mcp_server.agent_service import AgentReviewService

    try:
        service = AgentReviewService(repo)
        service._run(principal)
        if repo.detail(principal.case_id).case.status not in {"drafted", "awaiting_human"}:
            return False
        service._ensure_current(principal.case_id)
        repo.report(principal.case_id)
    except (ValueError, KeyError):
        return False
    return True


async def run_case(
    case_dir: Path, *, repo: Repository, out_dir: Path, settings: Settings | None = None, officer: Officer | None = None
) -> RunResult:
    try:
        settings = settings or Settings()
    except ValidationError:
        return RunResult("not_configured", message="未运行：尚未完整配置主模型和读取模型。")
    if not configured(settings):
        return RunResult("not_configured", message="未运行：模型配置或运行预算无效；时限须为 1 至 900 秒。")

    from openjiuwen.agent_teams.context import reset_session_id, set_session_id
    from openjiuwen.agent_teams.paths import reset_task_openjiuwen_home, set_task_openjiuwen_home
    from openjiuwen.core.session.agent_team import create_agent_team_session

    from loanreview.harness.team_spec import build_team_spec
    from loanreview.harness.transport import RoleTransport

    case_id = open_agent_case(repo, str(case_dir))
    run = begin_agent_run(repo, case_id)
    control = RunControl(settings.token_budget)
    from loanreview.harness.budget import BudgetCheckpoint

    budget = BudgetCheckpoint(repo, run.run_id, control)
    control.usage_checkpoint = budget
    tokens: dict[str, str] = {}
    owns_grants = False
    reviewers: dict[str, str] = {}
    start = time.monotonic()
    principal = AgentPrincipal("chief_reviewer", case_id, run.run_id)

    def issue(rid: str, role: str, tool: str, args: dict[str, Any], call_id: str, snapshot: str) -> str:
        if rid != run.run_id or role != principal.actor or call_id not in reviewers:
            raise ValueError("没有对应工具调用的可信审核员回复")
        return issue_tool_confirmation(repo, principal, tool, args, call_id, reviewers.pop(call_id), snapshot)

    runtime: RoleTransport | None = None
    trajectory: Trajectory | None = None
    evolution: Any = None
    home_path = settings.openjiuwen_home / run.run_id
    home = set_task_openjiuwen_home(str(home_path.resolve()))
    team: Any = None
    session_token = set_session_id(run.run_id)
    status: Literal["completed", "awaiting_human", "failed"] = "failed"
    message = "SDK 未完成本案报告"
    model_executed = False
    reply_task: asyncio.Task[None] | None = None
    handed_off = False

    def handoff_draft(boundary: str, request: Interaction | None = None) -> bool:
        nonlocal handed_off
        if not _web_draft_ready(repo, principal, officer):
            return False
        if request is not None:
            # A malformed/foreign ASK is a failure, not a successful phase boundary.
            snapshot_tool_confirmation(repo, principal, request.tool_name.removeprefix("mcp_lr_"), request.arguments)
        handed_off = True
        if trajectory is not None:
            trajectory.write("human_handoff", {"status": "awaiting_human", "event_type": boundary,
                                               "action": "fresh_web_confirmation_required"})
        return True

    async def reply_on_idle(state: dict[str, Any]) -> None:
        try:
            if officer is not None:
                reply = await officer.reply(state)
                if reply:
                    await team.interact(reply)
                    if trajectory is not None:
                        trajectory.write("human_message", {"status": "submitted"})
        except Exception:
            control.fail("人工交互适配器失败")

    async def event(value: Any) -> None:
        payload = dict(value.payload or {})
        if str(value.event_type) == "task_created":
            payload = {**control.task_records.get(payload.get("task_id", ""), {}), **payload}
        if evolution is not None:
            evolution.observe(str(value.event_type), payload)
        if trajectory is not None:
            trajectory.write(str(value.event_type), payload)

    async def consume() -> None:
        prompt = (
            (Path(__file__).parent / "prompts" / "start.md")
            .read_text(encoding="utf-8")
            .format(case_id=case_id)
        )
        inputs = {"query": prompt}
        # SDK 0.1.22 only binds the mailbox, task tables and harness with a
        # real AgentTeamSession. Scope its identity to the current attempt.
        session = create_agent_team_session(session_id=run.run_id, source_metadata_enabled=False)
        await session.pre_run(inputs=inputs)
        try:
            async with aclosing(team.stream(inputs, session=session)) as stream:
                await consume_session(stream)
        finally:
            async with asyncio.timeout(10):
                await session.post_run()

    async def consume_session(stream: Any) -> None:
        nonlocal status, message, model_executed, reply_task
        if trajectory is None:
            raise RuntimeError("运行轨迹未初始化")
        async for chunk in stream:
            trajectory.chunk(chunk)
            if str(getattr(chunk, "type", "")) == "__interaction__":
                if reply_task is not None:
                    reply_task.cancel()
                    await asyncio.gather(reply_task, return_exceptions=True)
                    reply_task = None
                request = _interaction(chunk)
                if handoff_draft("ask", request):
                    # No response or nonce is issued for this abandoned SDK
                    # request. Web actions must prepare fresh resource snapshots.
                    break
                if officer is None:
                    status, message = "awaiting_human", "运行等待人工确认；此入口未配置审核员交互适配器。"
                    return
                response = await officer.confirm(request)
                if (
                    response.interaction_id != request.interaction_id
                    or type(response.approved) is not bool
                    or not response.reviewer.strip()
                ):
                    raise ValueError("人工回复未绑定当前交互")
                if response.approved:
                    reviewers[request.tool_call_id] = response.reviewer
                resume = _resume_input(request, response)
                trajectory.write(
                    "human_response",
                    {
                        "interaction_id": request.interaction_id,
                        "decision": "approved" if response.approved else "rejected",
                        "approved": response.approved,
                        "tool_call_id": request.tool_call_id,
                        **tool_metadata(request.tool_name, request.arguments),
                    },
                )
                admission = await team.resume_interrupt(resume)
                if getattr(admission, "ok", None) is False:
                    reviewers.pop(request.tool_call_id, None)
                    control.fail("SDK 未接纳本次人工确认；未视为业务操作成功。")
                    trajectory.write("human_resume", {"status": "rejected", "interaction_id": request.interaction_id})
                    raise RuntimeError(control.reason)
            payload = getattr(chunk, "payload", None)
            if not isinstance(payload, dict) or payload.get("event_type") != "team.idle":
                continue
            # Temporary teams don't emit the persistent-team completion marker.
            # A model message or an idle board cannot authorize finalization.
            # Only the server's committed decision lets the host stop the stream.
            current_status = repo.detail(case_id).case.status
            if current_status == "decided":
                break
            if handoff_draft("idle"):
                break
            if officer is not None and (reply_task is None or reply_task.done()):
                if reply_task is not None:
                    await reply_task
                reply_task = asyncio.create_task(
                    reply_on_idle(
                        {
                            "case_id": case_id,
                            "run_id": run.run_id,
                            "status": current_status,
                            "pending": _human_pending(repo, case_id),
                        }
                    )
                )
        state = repo.detail(case_id).case.status
        model_executed = control.tokens_in + control.tokens_out > 0
        if state == "decided":
            status, message = "completed", "SDK 运行已完成，服务端已确认报告定稿。"
        elif state in {"drafted", "awaiting_human"}:
            status = "awaiting_human"
            message = ("模型审核阶段已结束，完整草稿已交给 Web 逐项裁决和定稿。" if handed_off
                       else "报告已起草，尚待人工裁决或定稿。")
        else:
            raise RuntimeError("SDK 流已结束，但服务端尚无完整报告")

    try:
        async with asyncio.timeout(settings.case_timeout_s):
            tokens = issue_agent_tokens(repo, run.run_id)
            owns_grants = True
            home_path.mkdir(parents=True, exist_ok=True, mode=0o700)
            trajectory = Trajectory(
                out_dir / run.run_id / "trajectory.jsonl",
                [settings.main.api_key.get_secret_value(), settings.reader.api_key.get_secret_value()],
            )
            trajectory.secrets.extend(tokens.values())
            runtime = RoleTransport(
                run.run_id,
                settings,
                tokens,
                issuer=issue,
                snapshotter=lambda rid, role, tool, args: snapshot_tool_confirmation(
                    repo, AgentPrincipal(role, case_id, rid), tool, args
                ),
            )
            await _preflight(settings, case_id, tokens)
            await runtime.register()
            from loanreview.harness.evolution import AgentEvolutionBridge

            evolution = AgentEvolutionBridge(settings, home_path, control)
            spec = build_team_spec(
                case_id,
                settings,
                var_dir=home_path,
                run_id=run.run_id,
                confirmation=runtime.confirmation,
                control=control,
                trajectory=trajectory,
                evolution_rail=evolution.rail,
                experience_snapshot=repo.skill_experience_snapshot(run.run_id),
            )
            team = spec.build()
            team.add_event_listener(event)
            consuming = asyncio.create_task(consume())
            failure = asyncio.create_task(control.failed.wait())
            try:
                done, _ = await asyncio.wait({consuming, failure}, return_when=asyncio.FIRST_COMPLETED)
                if failure in done:
                    raise RuntimeError(control.reason)
                await consuming
                if status in {"completed", "awaiting_human"} and not handed_off:
                    await evolution.generate_pending(repo, run.run_id)
            finally:
                consuming.cancel()
                failure.cancel()
                await asyncio.gather(consuming, failure, return_exceptions=True)
    except TimeoutError:
        status, message = "failed", "运行达到时限，已停止并撤销本次凭据。"
    except ModuleNotFoundError as exc:
        dependency = "aiosqlite" if exc.name == "aiosqlite" else "所需的 Python 模块"
        status, message = "failed", f"运行环境缺少 {dependency}，请使用 uv sync --frozen 安装锁定依赖。"
    except Exception:
        status, message = "failed", control.reason or "SDK 或 MCP 运行失败；未转为模型重试或 pipeline 成功。"
    finally:
        control.closed = True
        if reply_task is not None:
            reply_task.cancel()
            await asyncio.gather(reply_task, return_exceptions=True)
        model_executed = control.tokens_in + control.tokens_out > 0
        try:
            if team is not None:
                team.remove_event_listener(event)
                try:
                    async with asyncio.timeout(10):
                        await team.destroy_team(force=True)
                finally:
                    try:
                        async with asyncio.timeout(10):
                            await team.harness.dispose()
                    finally:
                        backend = getattr(team, "team_backend", None)
                        if backend is not None:
                            async with asyncio.timeout(10):
                                await backend.db.close()
        except Exception:
            message = (message if status == "failed" else "") + "运行已停止，团队资源回收未能完整确认。"
            status = "failed"
            if trajectory is not None:
                trajectory.write("cleanup_failed", {"status": "sdk_cleanup_incomplete"})
        finally:
            reset_session_id(session_token)
            reset_task_openjiuwen_home(home)
            try:
                if runtime is not None:
                    async with asyncio.timeout(10):
                        await runtime.close()
            except Exception:
                message = (message if status == "failed" else "") + "运行已停止，SDK 资源关闭未能完整确认。"
                status = "failed"
            finally:
                if owns_grants:
                    revoke_agent_tokens(repo, run.run_id)
                tokens.clear()
                from loanreview.store.agent_store import finish_agent_run

                total_in, total_out = budget.totals() if owns_grants else (0, 0)
                try:
                    if owns_grants:
                        finish_agent_run(
                            repo,
                            run.run_id,
                            error=message if status == "failed" else None,
                            input_tokens=control.tokens_in - control.reported_in,
                            output_tokens=control.tokens_out - control.reported_out,
                        )
                except ValueError:
                    status, message = "failed", "运行已停止，但服务端审核覆盖或报告验证未通过。"
    if trajectory is not None:
        trajectory.write("run_finished", {"status": status})
    result = RunResult(
        status,
        case_id,
        run.run_id,
        message,
        total_in,
        total_out,
        time.monotonic() - start,
        str(trajectory.path) if trajectory is not None else None,
        total_in + total_out > 0,
    )
    if trajectory is not None:
        (trajectory.path.parent / "result.json").write_text(json.dumps(asdict(result), ensure_ascii=False, indent=2))
    return result


class ConsoleOfficer:
    """Explicit local terminal confirmation; Enter/EOF never grants consent."""

    @staticmethod
    async def _line(prompt: str) -> str:
        import sys

        from loguru import logger

        logger.info(prompt)
        loop = asyncio.get_running_loop()
        future: asyncio.Future[str] = loop.create_future()
        descriptor = sys.stdin.fileno()

        def ready() -> None:
            if future.done():
                return
            value = sys.stdin.readline()
            if value:
                future.set_result(value.rstrip("\n"))
            else:
                future.set_exception(EOFError())

        loop.add_reader(descriptor, ready)
        try:
            return await future
        finally:
            loop.remove_reader(descriptor)

    async def confirm(self, request: Interaction) -> Any:
        from loguru import logger

        from loanreview.harness.officer import HumanResponse

        logger.info(
            "待确认 {} {}：{}",
            request.interaction_id,
            request.tool_name,
            json.dumps(request.arguments, ensure_ascii=False),
        )
        try:
            answer = await self._line("输入 APPROVE 批准本次操作，其他输入均拒绝：")
            reviewer = await self._line("审核员姓名：")
        except (EOFError, OSError, ValueError):
            return HumanResponse(request.interaction_id, False, "终端未确认", "终端未提供完整人工回复")
        return HumanResponse(
            request.interaction_id,
            answer.strip() == "APPROVE" and bool(reviewer.strip()),
            reviewer.strip() or "终端未署名",
            "",
        )

    async def reply(self, state: dict[str, Any]) -> str | None:
        from loguru import logger

        logger.info("当前服务端状态：{}", json.dumps(state, ensure_ascii=False))
        try:
            return await self._line("可输入对待裁决项的回复或补充指令；本消息只发给主审，不代替逐次审批：")
        except (EOFError, OSError, ValueError):
            return None


async def run_local_case(
    case_dir: Path, *, out_dir: Path, settings: Settings, officer: Officer | None = None
) -> RunResult:
    """Own the MCP lifetime using the same local database and allowed roots."""
    if not configured(settings):
        return RunResult("not_configured", message="未运行：模型配置或运行预算无效。")

    import os

    from loanreview.harness.mcp_proc import McpProcess
    from loanreview.harness.run_evidence import recovery, run_ids
    from loanreview.harness.tool_models import effective_service_settings, service_overrides
    from loanreview.mcp_server.__main__ import runtime_settings

    local = effective_service_settings(runtime_settings().model_copy(update=service_overrides(settings)))
    roots = [Path(path) for path in local.lr_allowed_roots.split(os.pathsep) if path.strip()]
    database = local.var_dir / "review.db"
    old_ids = run_ids(database)
    result = None
    repo = None
    try:
        async with McpProcess(
            local.var_dir,
            allowed_roots=roots,
            log_path=out_dir / "mcp.log",
            port=settings.mcp_port,
            llm_enabled=local.llm_enabled,
            service_settings=local,
        ) as server:
            connected = settings.model_copy(
                update={"mcp_host": "127.0.0.1", "mcp_port": server.port, "lr_home": local.var_dir}
            )
            repo = Repository(local)
            result = await run_case(
                case_dir, repo=repo, out_dir=out_dir, settings=connected, officer=officer,
            )
        return result
    except Exception:
        recovered = recovery(out_dir, database, known=asdict(result) if result else None, exclude_run_ids=old_ids)
        return RunResult(**recovered)
    finally:
        if repo is not None:
            repo.engine.dispose()


def main() -> int:
    import argparse
    from dataclasses import asdict

    from loguru import logger

    from loanreview.mcp_server.__main__ import runtime_settings

    parser = argparse.ArgumentParser(description="六角色真实 SDK 审核入口；可管理本次本地 MCP 服务")
    parser.add_argument("--case-dir", type=Path)
    parser.add_argument("--out-dir", type=Path, default=Path("var/agent_runs"))
    parser.add_argument("--check", action="store_true", help="只检查模型配置，不请求模型、不创建案件")
    parser.add_argument("--spawn-mcp", action="store_true", help="自动启动并回收本次 MCP；占用端口时换用空闲端口")
    args = parser.parse_args()
    try:
        settings = Settings()
    except ValidationError:
        logger.info("未运行：尚未完整配置 LR_MODEL_MAIN 与 LR_MODEL_READER。")
        return 2
    if not configured(settings):
        logger.info("未运行：模型或预算配置无效；运行时限须为 1 至 900 秒。")
        return 2
    if args.check:
        logger.info("模型配置完整；尚未调用模型或执行真实联调。")
        return 0
    if args.case_dir is None:
        parser.error("请提供 --case-dir 模拟材料目录")
    options = {"out_dir": args.out_dir, "settings": settings, "officer": ConsoleOfficer()}
    operation = (
        run_local_case(args.case_dir, **options)
        if args.spawn_mcp
        else run_case(args.case_dir, repo=Repository(runtime_settings()), **options)
    )
    result = asyncio.run(operation)
    serialized = json.dumps(asdict(result), ensure_ascii=False, indent=2)
    result_dir = args.out_dir / result.run_id if result.run_id else args.out_dir
    result_dir.mkdir(parents=True, exist_ok=True)
    (result_dir / "result.json").write_text(serialized + "\n", encoding="utf-8")
    logger.info("运行结果：{}", serialized)
    return 0 if result.status == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
