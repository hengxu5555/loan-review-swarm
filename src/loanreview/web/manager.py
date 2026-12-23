"""Single-host bounded SDK queue with durable safe events and session ownership."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import sqlite3
import tempfile
import threading
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from pydantic import ValidationError
from sqlmodel import Session, select
from starlette.exceptions import HTTPException

from loanreview.config import Settings as ServiceSettings
from loanreview.harness.mcp_proc import McpProcess
from loanreview.harness.officer import HumanResponse, Interaction
from loanreview.harness.run_case import RunResult, configured, run_case
from loanreview.harness.settings import Settings as RuntimeSettings
from loanreview.harness.tool_models import effective_service_settings, service_overrides
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.confirmations import issue_tool_confirmation, snapshot_tool_confirmation
from loanreview.mcp_server.envelope import canonical_args
from loanreview.schemas.tool_io import TOOL_INPUTS
from loanreview.security.redaction import redact
from loanreview.store.agent_store import open_agent_case
from loanreview.store.models import RunRow
from loanreview.store.repository import Repository

from .budget import DailyTokens
from .config import WebSettings
from .contracts import Confirm, StartRun
from .errors import error
from .materials import copy_materials

TERMINAL = {"completed", "failed", "cancelled"}
T = TypeVar("T")


def now() -> str:
    return datetime.now(UTC).isoformat()


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=".json-", delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(json.dumps(value, ensure_ascii=False, default=str))
            stream.flush()
            temporary.chmod(0o600)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


async def owned_thread(function: Callable[..., T], *args: Any) -> T:
    """Cancellation waits for this host-owned I/O before removing its directory."""
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.gather(task, return_exceptions=True)
        raise


@dataclass
class Pending:
    view: dict
    request: Interaction | None = None
    future: asyncio.Future | None = None
    used: bool = False


@dataclass
class Run:
    owner: str
    home: Path
    summary: dict
    request: dict
    events: list[dict] = field(default_factory=list)
    pending: dict[str, Pending] = field(default_factory=dict)
    repo: Repository | None = None
    officer: WebOfficer | None = None
    task: asyncio.Task | None = None
    io_lock: Any = field(default_factory=threading.RLock)
    resetting: bool = False
    active_requests: int = 0
    operation_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    requests_drained: asyncio.Event = field(default_factory=asyncio.Event)
    trajectory_offsets: dict[Path, int] = field(default_factory=dict)
    resume_check: tuple | None = None


@dataclass
class RunContext:
    manager: Manager
    record: Run
    repo: Repository
    case_dir: Path
    case_id: str
    settings: RuntimeSettings | None
    officer: WebOfficer


class WebOfficer:
    # The trusted Web host can finish review using fresh server-side actions
    # after the bounded model phase releases its SDK/MCP resources.
    handoff_complete_draft = True

    def __init__(self, manager: Manager, run: Run):
        self.manager, self.run = manager, run
        self.messages: asyncio.Queue[str] = asyncio.Queue(maxsize=20)

    async def confirm(self, request: Interaction) -> HumanResponse:
        await self.manager.refresh(self.run)
        pending = self.manager.challenge(
            self.run, request.tool_name.removeprefix("mcp_lr_"), request.arguments, source="sdk", request=request
        )
        future = asyncio.get_running_loop().create_future()
        pending.future = future
        self.run.summary["status"] = "awaiting_human"
        self.manager.emit(self.run, "confirmation_required", "等待逐次人工确认", {"confirmation": pending.view})
        try:
            return await future
        finally:
            pending.used = True
            if self.run.summary["status"] == "awaiting_human" and self.run.task and not self.run.task.done():
                self.run.summary["status"] = "running"
            self.manager.save(self.run)

    async def reply(self, state: dict[str, Any]) -> str | None:
        self.run.summary["status"] = "awaiting_human"
        self.manager.emit(self.run, "human_input_required", "主审等待审核员回复", state)
        return await self.messages.get()

    def say(self, message: str) -> None:
        try:
            self.messages.put_nowait(message)
        except asyncio.QueueFull as exc:
            raise error(429, "MESSAGE_LIMIT", "待处理消息过多，请等待主审处理") from exc


class Manager:
    def __init__(
        self,
        config: WebSettings,
        runtime: RuntimeSettings | None,
        executor: Callable[[RunContext], Awaitable[RunResult]] | None = None,
    ):
        if executor is not None and not config.test_mode:
            raise ValueError("测试执行器只能在显式 test_mode 下注入")
        self.config, self.runtime, self.executor = config, runtime, executor
        self.home = config.home.expanduser().resolve()
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.sessions: dict[str, dict] = {}
        self.runs: dict[str, Run] = {}
        self.waiting: deque[str] = deque()
        self.wake = asyncio.Event()
        self.workers: list[asyncio.Task] = []
        self.references = 0
        quota = self.home / "daily-quota.json"
        self.daily = json.loads(quota.read_text()) if quota.is_file() else {}
        self.tokens = DailyTokens(self.home / "daily-tokens.json", config.daily_token_budget)
        self.secrets = [config.access_password.get_secret_value()]
        if runtime:
            self.secrets += [
                alias.api_key.get_secret_value()
                for alias in (runtime.main, runtime.reader, runtime.judge, runtime.vlm)
                if alias
            ]
        for path in self.home.glob("sessions/*/session.json"):
            with suppress(OSError, ValueError, KeyError):
                session = json.loads(path.read_text())
                if session["expires"] > time.time() and path.parent.name == session["id"]:
                    self.sessions[session["token_hash"]] = session
        for path in self.home.glob("sessions/*/runs/*/run.json"):
            with suppress(OSError, ValueError, KeyError):
                data = json.loads(path.read_text())
                if path.parent.name != data["summary"]["id"] or path.parent.parent.parent.name != data["owner"]:
                    continue
                run = Run(data["owner"], path.parent, data["summary"], data["request"])
                events = path.parent / "events.jsonl"
                if events.is_file():
                    for line in events.read_text().splitlines():
                        with suppress(ValueError):
                            run.events.append(json.loads(line))
                self.recover_usage(run)
                if run.summary["status"] not in TERMINAL and not run.summary.get("finished_at"):
                    run.summary.update(status="failed", message="服务已重启；旧确认失效，请重新发起运行。")
                    self.save(run)
                self.runs[run.summary["id"]] = run
                if self.tokens.observe(run.summary, now()[:10]):
                    self.emit(run, "daily_budget_warning", "今日累计token达到告警线", self.tokens.view(now()[:10]))

    def recover_usage(self, run: Run):
        """Read only this run's committed counters after an interrupted host checkpoint."""
        database = run.home / "state" / "review.db"
        if not database.is_file() or database.is_symlink() or not run.summary.get("case_id"):
            return
        try:
            with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
                rows = connection.execute(
                    "SELECT run_id, tokens_in, tokens_out FROM runs WHERE case_id=? ORDER BY started_at",
                    (run.summary["case_id"],),
                ).fetchall()
            self.merge_usage(run, rows)
        except sqlite3.Error:
            run.summary["usage_recovery"] = "unavailable"

    @staticmethod
    def merge_usage(run: Run, rows: list[tuple[str, int, int]]):
        """Merge counters by SDK attempt; refresh/recovery never bill a row twice."""
        observed = run.summary.get("usage_by_sdk_run")
        if observed is None:
            observed = {}
            previous = run.summary.get("sdk_run_id")
            if previous:
                observed[previous] = {key: run.summary.get(key, 0) for key in ("tokens_in", "tokens_out")}
        for rid, incoming, outgoing in rows:
            previous = observed.get(rid, {"tokens_in": 0, "tokens_out": 0})
            observed[rid] = {"tokens_in": max(previous["tokens_in"], incoming),
                             "tokens_out": max(previous["tokens_out"], outgoing)}
        run.summary["usage_by_sdk_run"] = observed
        for key in ("tokens_in", "tokens_out"):
            run.summary[key] = max(run.summary.get(key, 0), sum(item[key] for item in observed.values()))
        if rows:
            run.summary["sdk_run_id"] = rows[-1][0]
        run.summary["model_executed"] = bool(run.summary.get("model_executed", False)
                                              or run.summary["tokens_in"] + run.summary["tokens_out"] > 0)

    @property
    def model_ready(self) -> bool:
        return bool(self.runtime and configured(self.runtime))

    async def start(self):
        self.references += 1
        if not self.workers:
            self.workers = [asyncio.create_task(self.worker()) for _ in range(self.config.max_concurrency)]

    async def close(self):
        self.references -= 1
        if self.references:
            return
        for run in self.runs.values():
            if run.task and not run.task.done() and not run.task.cancelling():
                run.task.cancel()
        await asyncio.gather(*(run.task for run in self.runs.values() if run.task), return_exceptions=True)
        for worker in self.workers:
            worker.cancel()
        await asyncio.gather(*self.workers, return_exceptions=True)
        self.workers.clear()
        for run in self.runs.values():
            if run.repo:
                run.repo.engine.dispose()

    def authenticate(self, cookie: str | None) -> dict:
        session = self.sessions.get(digest(cookie or ""))
        if not session or session["expires"] <= time.time():
            raise error(401, "UNAUTHENTICATED", "请先输入访问口令登录")
        return session

    def login(self, password: str) -> tuple[dict, str]:
        expected = self.config.access_password.get_secret_value()
        if not expected:
            raise error(503, "ACCESS_NOT_CONFIGURED", "服务尚未配置访问口令")
        if not secrets.compare_digest(password, expected):
            raise error(401, "BAD_PASSWORD", "访问口令不正确")
        token = secrets.token_urlsafe(48)
        session = {
            "id": uuid.uuid4().hex,
            "token_hash": digest(token),
            "csrf": secrets.token_urlsafe(32),
            "expires": time.time() + self.config.session_hours * 3600,
        }
        self.sessions[session["token_hash"]] = session
        write_json(self.home / "sessions" / session["id"] / "session.json", session)
        return session, token

    def samples(self) -> list[dict]:
        result = []
        for split in ("dev", "evolution"):
            folder = self.config.samples_dir / split
            for path in sorted(folder.glob(f"{split}-???")):
                if path.is_symlink() or not (path / "docs").is_dir():
                    continue
                review_date = None
                for name in ("manifest.json", "case.json"):
                    metadata = path / name
                    if metadata.is_file() and not metadata.is_symlink() and metadata.stat().st_size < 1_000_000:
                        with suppress(ValueError):
                            value = json.loads(metadata.read_text())
                            if isinstance(value, dict):
                                review_date = value.get("review_date") or review_date
                result.append(
                    {
                        "id": path.name,
                        "label": f"合成{'开发' if split == 'dev' else '演进'}案件 {path.name}",
                        "description": "程序生成的模拟材料；实际审核由配置的模型与工具执行。",
                        "split": split,
                        "review_date": review_date,
                        "problem_types": [],
                    }
                )
        return result

    def require_session_owner(self, owner: str):
        if not any(item["id"] == owner and item["expires"] > time.time() for item in self.sessions.values()):
            raise error(401, "UNAUTHENTICATED", "会话已退出或过期，请重新登录")

    def own(self, owner: str, run_id: str) -> Run:
        self.require_session_owner(owner)
        run = self.runs.get(run_id)
        if run is None or run.owner != owner:
            raise error(404, "RUN_NOT_FOUND", "运行不存在或不属于当前会话")
        if run.resetting:
            raise error(409, "RUN_RESETTING", "运行正在清理，请稍后刷新")
        return run

    def save(self, run: Run):
        run.summary["updated_at"] = now()
        run.summary["message"] = redact(run.summary.get("message", ""), self.secrets)
        write_json(run.home / "run.json", {"owner": run.owner, "summary": run.summary, "request": run.request})

    def emit(self, run: Run, kind: str, title: str, data: dict | None = None):
        run.resume_check = None
        # Keep numeric token counters while recursively redacting each value.
        clean = {
            key: redact(value, self.secrets)
            for key, value in (data or {}).items()
            if key not in {"api_key", "token", "password", "authorization", "cookie"}
        }
        item = {
            "id": len(run.events) + 1,
            "at": now(),
            "kind": kind,
            "role": clean.get("member_name") or clean.get("role"),
            "title": redact(title, self.secrets),
            "data": clean,
        }
        run.events.append(item)
        with (run.home / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(item, ensure_ascii=False) + "\n")
        self.save(run)

    def view(self, run: Run) -> dict:
        queued = list(self.waiting)
        active = run.summary["status"] == "queued" or bool(run.task and not run.task.done())
        return {
            **run.summary,
            "execution_active": active,
            "resume_available": bool(run.summary.get("resume_available", False) and not active
                                     and run.summary["status"] == "failed" and self.runtime
                                     and self.runtime.flow_segment_documents),
            "queue_position": queued.index(run.summary["id"]) + 1 if run.summary["id"] in queued else None,
        }

    def source(self, owner: str, request: StartRun) -> Path:
        if request.sample_id:
            item = next((item for item in self.samples() if item["id"] == request.sample_id), None)
            if item is None:
                raise error(404, "SAMPLE_NOT_FOUND", "预置案件不存在")
            return self.config.samples_dir / item["split"] / item["id"]
        path = self.home / "sessions" / owner / "uploads" / str(request.upload_id)
        if not (path / "upload.json").is_file():
            raise error(404, "UPLOAD_NOT_FOUND", "上传材料不存在或不属于当前会话")
        return path

    def enqueue(self, owner: str, request: StartRun) -> Run:
        self.require_session_owner(owner)
        self.source(owner, request)
        if request.inherit_run_id:
            self.own(owner, request.inherit_run_id)
        if not self.model_ready and self.executor is None:
            raise error(503, "MODEL_NOT_CONFIGURED", "主模型与读取模型尚未完整配置，未启动任何模型运行。")
        if len(self.waiting) >= self.config.max_queued:
            raise error(429, "QUEUE_FULL", "运行队列已满，请稍后重试")
        today = now()[:10]
        # Shared access password has one global daily run cap; a new session cannot bypass it.
        if self.daily.get(today, 0) >= self.config.daily_runs:
            raise error(429, "DAILY_LIMIT", "今日运行次数达到上限")
        rid = uuid.uuid4().hex
        home = self.home / "sessions" / owner / "runs" / rid
        home.mkdir(parents=True, mode=0o700)
        run = Run(
            owner,
            home,
            {
                "id": rid,
                "case_id": None,
                "sdk_run_id": None,
                "status": "queued",
                "mode": request.mode,
                "source_label": request.sample_id or "上传材料",
                "created_at": now(),
                "updated_at": now(),
                "tokens_in": 0,
                "tokens_out": 0,
                "model_executed": False,
                "execution": "test_injected" if self.executor else "real_sdk",
                "message": "已排队，等待运行资源",
                "attempt": 1,
            },
            request.model_dump(mode="json"),
        )
        self.daily[today] = self.daily.get(today, 0) + 1
        write_json(self.home / "daily-quota.json", self.daily)
        self.runs[rid] = run
        self.waiting.append(rid)
        self.emit(run, "queued", "案件已加入队列")
        self.wake.set()
        return run

    async def resume(self, owner: str, rid: str) -> Run:
        from .resume import validate_resume

        run = self.own(owner, rid)
        async with run.operation_lock:
            if run.summary["status"] != "failed" or (run.task and not run.task.done()):
                raise error(409, "RUN_ACTIVE", "仅已停止的失败运行可由本人明确续跑")
            if not self.model_ready and self.executor is None:
                raise error(503, "MODEL_NOT_CONFIGURED", "模型未配置，未启动续跑")
            fingerprint = await owned_thread(validate_resume, self, run)
            self.own(owner, rid)
            if len(self.waiting) >= self.config.max_queued:
                raise error(429, "QUEUE_FULL", "运行队列已满，请稍后重试")
            today = now()[:10]
            if self.daily.get(today, 0) >= self.config.daily_runs:
                raise error(429, "DAILY_LIMIT", "今日运行次数达到上限")
            # Old files remain available for audit, but their frames must not be re-emitted.
            run.trajectory_offsets = {path: path.stat().st_size
                                      for path in (run.home / "output").glob("*/trajectory.jsonl")}
            for pending in run.pending.values():
                pending.used = True
                if pending.future and not pending.future.done():
                    pending.future.cancel()
            run.summary.update(status="queued", attempt=run.summary.get("attempt", 1) + 1,
                               previous_sdk_run_id=run.summary["sdk_run_id"], materials_fingerprint=fingerprint,
                               resume_available=False,
                               message="审核员已明确请求续跑；保留同案字段，新建 SDK 尝试与凭据")
            run.summary.pop("finished_at", None)
            self.daily[today] = self.daily.get(today, 0) + 1
            write_json(self.home / "daily-quota.json", self.daily)
            self.waiting.append(rid)
            self.emit(run, "resume_requested", "审核员已请求分段续跑", {
                "attempt": run.summary["attempt"], "previous_sdk_run_id": run.summary["previous_sdk_run_id"],
            })
            self.wake.set()
            return run

    async def worker(self):
        while True:
            if not self.waiting:
                self.wake.clear()
                await self.wake.wait()
                continue
            rid = self.waiting.popleft()
            run = self.runs[rid]
            if run.summary["status"] != "queued":
                continue
            run.task = asyncio.create_task(self.execute(run))
            await asyncio.gather(run.task, return_exceptions=True)

    def repository(self, run: Run) -> Repository:
        with run.io_lock:
            if run.repo:
                return run.repo
            home = run.home / "state"
            config = effective_service_settings(
                ServiceSettings(
                    _env_file=None,
                    lr_home=home,
                    var_dir=home,
                    db_url=f"sqlite:///{home / 'review.db'}",
                    data_dir=run.home / "materials",
                    lr_allowed_roots=str(run.home / "materials"),
                    **service_overrides(self.runtime),
                )
            )
            run.repo = Repository(config)
            return run.repo

    async def refresh(self, run: Run):
        if run.repo:
            with Session(run.repo.engine) as session:
                rows = session.exec(select(RunRow).where(RunRow.case_id == run.summary.get("case_id"))
                                    .order_by(RunRow.started_at)).all()
                self.merge_usage(run, [(row.run_id, row.tokens_in, row.tokens_out) for row in rows])

        run.summary["usage_status"] = (
            "observed"
            if run.summary["tokens_in"] + run.summary["tokens_out"] > 0
            else "unknown"
            if run.summary["model_executed"]
            else "not_run"
        )
        if self.tokens.observe(run.summary, now()[:10]):
            self.emit(run, "daily_budget_warning", "今日累计token达到告警线", self.tokens.view(now()[:10]))
        await self.resume_availability(run)

    async def resume_availability(self, run: Run):
        """A cached UI hint only; POST and execution both revalidate all gates."""
        from .resume import validate_resume

        eligible = bool(self.runtime and self.runtime.flow_segment_documents and run.summary.get("mode") == "flow"
                        and run.summary["status"] == "failed" and (self.model_ready or self.executor is not None))
        key = (eligible, run.summary.get("sdk_run_id"), run.summary.get("attempt", 1), len(run.pending))
        if key == run.resume_check:
            return
        run.summary.update(resume_available=False, resume_reason="仅已停止且符合分段开发样例条件的失败 Flow 可续跑")
        if eligible:
            try:
                await owned_thread(validate_resume, self, run)
                run.summary.update(
                    resume_available=True, resume_reason="可保留已有字段续跑；启动前再次核对材料与审批状态",
                )
            except HTTPException as exc:
                run.summary["resume_reason"] = exc.detail["message"]
            except (OSError, ValueError, KeyError):
                run.summary["resume_reason"] = "续跑前状态未能完整核验，请新建重试"
        run.resume_check = key

    def read_trajectory(self, run: Run):
        for path in (run.home / "output").glob("*/trajectory.jsonl"):
            with path.open(encoding="utf-8") as stream:
                stream.seek(run.trajectory_offsets.get(path, 0))
                while True:
                    position = stream.tell()
                    line = stream.readline()
                    if not line or not line.endswith("\n"):
                        run.trajectory_offsets[path] = position
                        break
                    run.trajectory_offsets[path] = stream.tell()
                    with suppress(ValueError):
                        event = json.loads(line)
                        self.emit(run, event.get("kind", "sdk_event"), event.get("kind", "SDK 事件"),
                                  {**event.get("data", {}), "sdk_run_id": path.parent.name})

    async def watch(self, run: Run):
        while True:
            self.read_trajectory(run)
            await self.refresh(run)
            await asyncio.sleep(0.2)

    async def execute(self, run: Run):
        run.summary.update(status="running", message="正在初始化独立运行环境")
        self.emit(run, "starting", "开始运行")
        watcher = None
        try:
            request = StartRun.model_validate(run.request)
            repo = self.repository(run)
            if run.summary.get("attempt", 1) > 1:
                from .resume import validate_resume

                await owned_thread(validate_resume, self, run)
                cid = run.summary["case_id"]
            else:
                await owned_thread(
                    copy_materials, self.source(run.owner, request), run.home / "materials", request.review_date
                )
                cid = await owned_thread(open_agent_case, repo, run.home / "materials", request.review_date)
            run.summary["case_id"] = cid
            if request.inherit_run_id:
                from .assets import inherit_assets

                inherit_assets(self, run, self.own(run.owner, request.inherit_run_id))
            run.officer = WebOfficer(self, run)
            self.emit(run, "case_opened", "材料已登记，原文先行", {"case_id": cid})
            context = RunContext(self, run, repo, run.home / "materials", cid, self.runtime, run.officer)
            watcher = asyncio.create_task(self.watch(run))
            result = await (self.executor(context) if self.executor else self.real_execute(context))
            run.summary.update(
                status=result.status if result.status != "not_configured" else "failed",
                model_executed=run.summary.get("model_executed", False) or result.model_executed,
                message=redact(result.message, self.secrets),
            )
            if result.run_id:
                self.merge_usage(run, [(result.run_id, result.tokens_in, result.tokens_out)])
            else:
                run.summary["tokens_in"] = max(run.summary.get("tokens_in", 0), result.tokens_in)
                run.summary["tokens_out"] = max(run.summary.get("tokens_out", 0), result.tokens_out)
        except asyncio.CancelledError:
            run.summary.update(status="cancelled", message="运行已取消，保留已完成部分")
        except Exception:
            run.summary.update(status="failed", message="运行未完成；已保留可核实的事件、用量及案件状态。")
        finally:
            if watcher:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
                self.read_trajectory(run)
            await self.refresh(run)
            for pending in run.pending.values():
                pending.used = True
                if pending.future and not pending.future.done():
                    pending.future.cancel()
            run.summary["finished_at"] = now()
            self.emit(run, "run_finished", "本次运行已结束", {"status": run.summary["status"]})

    async def real_execute(self, context: RunContext) -> RunResult:
        assert context.settings is not None
        run, repo = context.record, context.repo
        async with McpProcess(
            run.home / "state",
            allowed_roots=[context.case_dir],
            port=0,
            log_path=run.home / "mcp.log",
            llm_enabled=repo.settings.llm_enabled,
            service_settings=repo.settings,
        ) as server:
            settings = context.settings.model_copy(
                update={
                    "mcp_host": "127.0.0.1",
                    "mcp_port": server.port,
                    "openjiuwen_home": run.home / "sdk",
                    "lr_home": run.home / "state",
                }
            )
            executor = run_case
            if run.summary["mode"] == "flow":
                from loanreview.harness.flow_runner import run_flow

                executor = run_flow
            return await executor(
                context.case_dir, repo=repo, out_dir=run.home / "output", settings=settings, officer=context.officer
            )

    async def cancel(self, run: Run):
        if run.summary["status"] == "queued":
            with suppress(ValueError):
                self.waiting.remove(run.summary["id"])
            run.summary.update(status="cancelled", message="已取消排队", finished_at=now())
            self.emit(run, "cancelled", "已取消排队")
        elif run.task and not run.task.done():
            if not run.task.cancelling():
                run.task.cancel()
            await asyncio.gather(run.task, return_exceptions=True)
        return self.view(run)

    def principal(self, run: Run) -> AgentPrincipal:
        if not run.summary.get("case_id") or not run.summary.get("sdk_run_id"):
            raise error(409, "NO_ACTIVE_RUN", "案件尚无可确认的 SDK 运行")
        return AgentPrincipal("chief_reviewer", run.summary["case_id"], run.summary["sdk_run_id"])

    def challenge(self, run: Run, tool: str, arguments: dict, *, source="web", request=None) -> Pending:
        principal = self.principal(run)
        args = dict(arguments)
        expected = {"actor": "chief_reviewer", "case_id": principal.case_id}
        for key, value in expected.items():
            if key in args and args[key] != value:
                raise error(409, "SCOPE_MISMATCH", "操作参数不属于当前案件或主审角色")
            if key in TOOL_INPUTS[tool].model_fields:
                args[key] = value
        try:
            validated = TOOL_INPUTS[tool].model_validate(args)
            args = dict(request.arguments) if request is not None else validated.model_dump(mode="json")
            version = snapshot_tool_confirmation(self.repository(run), principal, tool, args)
        except (ValueError, KeyError, ValidationError) as exc:
            raise error(409, "RESOURCE_INVALID", "当前资源不能执行这项操作，请刷新案件") from exc
        iid = request.interaction_id if request else "web-" + uuid.uuid4().hex
        if iid in run.pending:
            raise error(409, "INTERRUPT_REPLAY", "该确认中断已存在或已被使用")
        view = {
            "id": iid,
            "interaction_id": iid,
            "tool_call_id": request.tool_call_id if request else iid,
            "tool_name": tool,
            "arguments": args,
            "args_sha": digest(canonical_args(args)),
            "resource_version": version,
            "created_at": now(),
            "source": source,
        }
        pending = Pending(view, request)
        run.pending[iid] = pending
        return pending

    async def confirm(self, run: Run, iid: str, body: Confirm):
        async with run.operation_lock:
            return await self._confirm(run, iid, body)

    async def _confirm(self, run: Run, iid: str, body: Confirm):
        pending = run.pending.get(iid)
        if pending is None or pending.used or (pending.future is not None and pending.future.done()):
            raise error(409, "CONFIRMATION_EXPIRED", "确认已过期或已使用")
        view = pending.view
        if body.args_sha != view["args_sha"] or body.resource_version != view["resource_version"]:
            raise error(409, "CONFIRMATION_MISMATCH", "确认参数或资源版本不匹配，请刷新后重新确认")
        principal = self.principal(run)
        try:
            current = snapshot_tool_confirmation(self.repository(run), principal, view["tool_name"], view["arguments"])
        except (ValueError, KeyError):
            current = None
        if current != body.resource_version:
            pending.used = True
            if pending.future and not pending.future.done():
                pending.future.set_result(HumanResponse(iid, False, body.reviewer, "资源已更新，本次授权失效"))
            raise error(409, "RESOURCE_CHANGED", "审核期间资源已更新，本次确认失效")
        pending.used = True
        if pending.future is not None:
            pending.future.set_result(HumanResponse(iid, body.approved, body.reviewer, body.feedback))
        elif body.approved:
            from loanreview.mcp_server.agent_service import AgentReviewService

            def invoke_confirmed_tool() -> dict[str, Any]:
                try:
                    nonce = issue_tool_confirmation(
                        self.repository(run),
                        principal,
                        view["tool_name"],
                        view["arguments"],
                        iid,
                        body.reviewer,
                        body.resource_version,
                    )
                except (ValueError, KeyError):
                    raise error(409, "RESOURCE_CHANGED", "签发前资源已更新或本次授权失效，请刷新后重新确认") from None
                return AgentReviewService(self.repository(run)).dispatch(
                    view["tool_name"],
                    view["arguments"],
                    principal=principal,
                    confirmation_nonce=nonce,
                    raw_args=view["arguments"],
                )

            result = await owned_thread(invoke_confirmed_tool)
            if not result.get("ok"):
                raise error(409, result["error"]["code"], result["error"]["message"])
            if view["tool_name"] == "report_finalize":
                run.summary.update(status="completed", message="意见书已由审核员确认定稿。")
            if run.officer and run.task and not run.task.done():
                run.officer.say("审核员已确认并完成一次操作，请读取最新案件状态后继续。")
        self.emit(
            run,
            "human_confirmation",
            "审核员已提交逐次确认",
            {
                "tool_name": view["tool_name"],
                "approved": body.approved,
                "interaction_id": iid,
                "reviewer": body.reviewer,
            },
        )
        return {"accepted": True}
