"""Async team lifecycle with atomic staging commit and one local fallback."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from loanreview.config import Settings
from loanreview.pipeline.orchestrator import execute_run
from loanreview.store.models import RunRow
from loanreview.store.repository import Repository
from loanreview.swarm.control import MEMBERS, RunControl
from loanreview.swarm.events import to_ui_event


def is_available(settings: Settings) -> bool:
    return bool(settings.swarm_enabled and settings.llm_api_key.get_secret_value().strip()
                and settings.llm_api_base.strip() and settings.llm_model_main.strip() and settings.mcp_url.strip())


class TeamSession(Protocol):
    async def start(self) -> None: ...
    def stream(self, query: str) -> AsyncIterator[Any]: ...
    async def say(self, message: str) -> bool: ...
    async def close(self) -> None: ...


def build_session(settings: Settings, case_id: str, run_id: str, control: RunControl,
                  tokens: dict[str, str], on_event: Callable[[str, dict[str, Any]], Awaitable[None]]) -> TeamSession:
    # Pipeline imports must not initialize the SDK or require model configuration.
    from loanreview.swarm.sdk import SDKSession

    return SDKSession(settings, case_id, run_id, control, tokens, on_event)


@dataclass
class LiveRun:
    repo: Repository
    run: RunRow
    control: RunControl
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    closing: asyncio.Event = field(default_factory=asyncio.Event)
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    session: TeamSession | None = None
    task: asyncio.Task[None] | None = None
    deadline: float = 0
    resume_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


RUNS: dict[str, LiveRun] = {}
IDLE_SECONDS = 30 * 60


def _prompt(name: str) -> str:
    return (Path(__file__).parent / "prompts" / f"{name}.md").read_text(encoding="utf-8")


def _usage(live: LiveRun) -> None:
    control = live.control
    incoming, outgoing = control.tokens_in - control.reported_in, control.tokens_out - control.reported_out
    if incoming or outgoing:
        # Repository usage is additive. Set the watermark before the write: an
        # over-budget write persists the usage and then raises intentionally.
        control.reported_in, control.reported_out = control.tokens_in, control.tokens_out
    # Also checks the shared total that includes semantic-model MCP calls.
    live.repo.record_swarm_usage(live.run.run_id, incoming, outgoing)


def _publish_experiences(live: LiveRun) -> None:
    # Only a successful staging commit may expose SDK-generated proposals.
    # Failed/fallback runs discard the in-memory candidates with their team.
    if not live.control.committed:
        return
    drafts, live.control.experience_drafts = live.control.experience_drafts, []
    for skill_id, context, change, score in drafts:
        try:
            if live.control.experience_sink is not None:
                live.control.experience_sink(skill_id, context, change, score)
        except ValueError:
            live.repo.publish(live.run.case_id, "经验候选未通过存储约束，未加入审批库", run_id=live.run.run_id,
                              kind="swarm", detail={"skill_id": skill_id})


async def _consume(live: LiveRun, query: str) -> None:
    assert live.session is not None
    stream = live.session.stream(query)
    chunks: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=64)

    async def pump() -> None:
        try:
            async for item in stream:
                await chunks.put(("chunk", item))
        except Exception:
            await chunks.put(("error", None))
        else:
            await chunks.put(("end", None))

    # Keep all generator iterations in one task: the SDK uses task-local
    # ContextVars for its runtime home and model attribution.
    producer = asyncio.create_task(pump())
    next_chunk: asyncio.Task[tuple[str, Any]] | None = None
    stop = asyncio.create_task(live.closing.wait())
    failed = asyncio.create_task(live.control.failed.wait())
    wake = asyncio.create_task(live.wake.wait())
    try:
        while not live.closing.is_set():
            if next_chunk is None:
                next_chunk = asyncio.create_task(chunks.get())
            remaining = live.deadline - time.monotonic()
            if remaining <= 0:
                if live.control.committed and not live.wake.is_set():
                    return
                raise TimeoutError
            done, _ = await asyncio.wait({next_chunk, stop, failed, wake}, timeout=min(remaining, 30),
                                         return_when=asyncio.FIRST_COMPLETED)
            _usage(live)
            if failed in done:
                raise ValueError(live.control.reason)
            if stop in done:
                return
            if wake in done:
                live.wake.clear()
                wake = asyncio.create_task(live.wake.wait())
            if next_chunk not in done:
                continue
            outcome, chunk = next_chunk.result()
            if outcome == "error":
                raise ValueError("蜂群流异常")
            if outcome == "end":
                if not live.control.committed:
                    raise ValueError("蜂群流结束但未完成复核和覆盖校验")
                return
            next_chunk = None
            payload = getattr(chunk, "payload", {})
            marker = payload.get("event_type") if isinstance(payload, dict) else None
            if marker in {"team.idle", "team.completed"}:
                if not live.control.committed:
                    if not live.control.complete:
                        raise ValueError("蜂群任务图或交叉复核未完成")
                    live.repo.complete_swarm_run(live.run.run_id)
                    live.control.committed = True
                    _publish_experiences(live)
                    live.repo.publish(live.run.case_id, "蜂群审核完成，等待人工裁决", run_id=live.run.run_id,
                                      kind="swarm", detail={"effective_mode": "swarm", "status": "completed"})
                    live.ready.set()
                live.deadline = time.monotonic() + IDLE_SECONDS
                if marker == "team.completed":
                    return
    finally:
        pending = [task for task in (producer, next_chunk, stop, failed, wake) if task is not None]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


async def _serve(live: LiveRun) -> None:
    repo, run, control = live.repo, live.run, live.control
    reason = "蜂群运行未完成"
    cancelled = False
    try:
        if not is_available(repo.settings):
            raise ValueError("蜂群配置不完整")
        tokens = repo.issue_swarm_tokens(run.run_id, MEMBERS)
        control.skill_snapshot = repo.skill_experience_snapshot(run.run_id).model_dump(mode="json")
        control.usage_checkpoint = lambda: _usage(live)

        def propose(skill_id: str, context: str, change: dict[str, str], score: float | None) -> None:
            repo.propose_skill_experience(run.run_id, skill_id, context, change, source="sdk", score=score)

        control.experience_sink = propose

        async def on_event(event_type: str, payload: dict[str, Any]) -> None:
            control.observe(event_type, payload)
            ui = to_ui_event(event_type, payload)
            if ui is not None:
                repo.publish(run.case_id, run_id=run.run_id, **ui)

        live.session = build_session(repo.settings, run.case_id, run.run_id, control, tokens, on_event)
        live.deadline = time.monotonic() + repo.settings.swarm_timeout_seconds
        await asyncio.wait_for(live.session.start(), timeout=repo.settings.swarm_timeout_seconds)
        query = _prompt("_start").replace("{{case_id}}", run.case_id)
        while not live.closing.is_set():
            await _consume(live, query)
            if live.closing.is_set() or time.monotonic() >= live.deadline:
                break
            # SDK completed streams can be resumed with an empty query. The
            # human message is already delivered through human_agent_say.
            stop = asyncio.create_task(live.closing.wait())
            wake = asyncio.create_task(live.wake.wait())
            failed = asyncio.create_task(control.failed.wait())
            try:
                done, _ = await asyncio.wait({stop, wake, failed}, timeout=max(0, live.deadline-time.monotonic()),
                                             return_when=asyncio.FIRST_COMPLETED)
                if failed in done:
                    raise ValueError(control.reason)
                if stop in done or wake not in done:
                    break
                live.wake.clear()
                query = ""
            finally:
                for task in (stop, wake, failed):
                    task.cancel()
                await asyncio.gather(stop, wake, failed, return_exceptions=True)
    except asyncio.CancelledError:
        cancelled = True
        reason = "蜂群服务已停止"
    except TimeoutError:
        reason = "蜂群超过运行时限"
    except Exception:
        # Never copy arbitrary SDK/provider exceptions into UI/logs: HTTP errors
        # may include request headers, raw prompts or credentials.
        reason = control.reason or "蜂群连接、模型或完整性校验未完成"
    finally:
        control.closed = True
        repo.revoke_swarm_tokens(run.run_id)
        if live.session is not None:
            with suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(live.session.close(), timeout=10)
        with suppress(Exception):
            _usage(live)
        try:
            if not control.committed:
                if cancelled:
                    repo.fail_run(run.run_id, reason)
                else:
                    fallback = repo.fallback_swarm_run(run.run_id, reason)
                    await asyncio.to_thread(execute_run, repo, fallback)
            elif not live.closing.is_set():
                repo.publish(run.case_id, "蜂群会话已关闭，审核结论已保留", run_id=run.run_id, kind="swarm",
                             detail={"status": "closed"})
        finally:
            live.ready.set()
            if RUNS.get(run.case_id) is live:
                RUNS.pop(run.case_id, None)


async def execute_swarm(repo: Repository, run: RunRow) -> None:
    existing = RUNS.get(run.case_id)
    if existing is not None:
        if existing.repo.engine.url != repo.engine.url:
            raise ValueError("相同案件编号已绑定其他存储，不能复用蜂群")
        if existing.run.run_id == run.run_id:
            await existing.ready.wait()
            return
        if not existing.control.committed:
            raise ValueError("案件已有蜂群运行")
        await close_case(run.case_id)
    if run.mode != "swarm":
        await asyncio.to_thread(execute_run, repo, run)
        return
    live = LiveRun(repo, run, RunControl(repo.settings.swarm_token_budget))
    RUNS[run.case_id] = live
    live.task = asyncio.create_task(_serve(live), name=f"loanreview-swarm-{run.run_id}")
    live.task.add_done_callback(lambda _: live.ready.set())
    await live.ready.wait()
    if live.task.done():
        live.task.result()


async def start_case(repo: Repository, case_id: str) -> RunRow:
    run = repo.begin_run(case_id, "swarm")
    await execute_swarm(repo, run)
    return run


async def resume_case(repo: Repository, case_id: str, message: str) -> None:
    live = RUNS.get(case_id)
    if live is None or live.control.closed or live.session is None:
        return
    if live.repo.engine.url != repo.engine.url or not live.control.committed:
        raise ValueError("蜂群运行尚未完成或案件存储不匹配")
    async with live.resume_lock:
        content = _prompt("_resume") + "\n\n审核工作台消息：\n" + message[:4000]
        try:
            delivered = await asyncio.wait_for(live.session.say(content), timeout=10)
        except Exception:
            delivered = False
        if not delivered:
            live.control.fail("人工消息未送达蜂群，已保留工作台裁决")
            return
        live.deadline = time.monotonic() + repo.settings.swarm_resume_timeout_seconds
        live.wake.set()
        repo.publish(case_id, "人工裁决已通知主审", run_id=live.run.run_id, kind="swarm",
                     detail={"status": "resumed"})


async def close_case(case_id: str) -> None:
    live = RUNS.get(case_id)
    if live is None:
        return
    live.closing.set()
    live.control.closed = True
    if live.task is not None:
        try:
            await asyncio.wait_for(asyncio.shield(live.task), timeout=15)
        except TimeoutError:
            live.task.cancel()
            await asyncio.gather(live.task, return_exceptions=True)


async def close_all() -> None:
    await asyncio.gather(*(close_case(case_id) for case_id in list(RUNS)))
