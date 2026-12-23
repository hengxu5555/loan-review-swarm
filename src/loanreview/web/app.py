"""WS3 browser host. Production execution is exclusively the configured SDK."""

from __future__ import annotations

import asyncio
import html
import json
import secrets
import shutil
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import ValidationError
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from loanreview.docs.errors import DocFieldError
from loanreview.harness.settings import Settings as RuntimeSettings
from loanreview.mcp_server.agent_service import AgentReviewService
from loanreview.security.redaction import redact
from loanreview.store.repository import Conflict

from . import readers
from .boundary import RequestBoundary, origin_tuple
from .config import WebSettings
from .contracts import Action, Confirm, DraftReport, Login, Message, StartRun
from .errors import error
from .manager import Manager, owned_thread, write_json
from .materials import unpack

AUTO = object()


def create_app(config: WebSettings | None = None, *, runtime: Any = AUTO, executor=None) -> FastAPI:
    config = config or WebSettings()
    if runtime is AUTO:
        try:
            runtime = RuntimeSettings()
        except ValidationError:
            runtime = None
    manager = Manager(config, runtime, executor)
    attempts: dict[str, deque] = defaultdict(deque)

    @asynccontextmanager
    async def lifespan(app):
        await manager.start()
        yield
        await manager.close()

    app = FastAPI(title="放款审核蜂群 · 六角色实时工作台", version="0.3.0", lifespan=lifespan)
    app.state.manager = manager

    @app.middleware("http")
    async def session_boundary(request: Request, call_next):
        if request.url.path.startswith("/api/v2"):
            origin = request.headers.get("origin")
            expected_origin = config.public_origin or f"{request.url.scheme}://{request.headers.get('host', '')}"
            try:
                same_origin = not origin or origin_tuple(origin) == origin_tuple(expected_origin)
            except ValueError:
                same_origin = False
            if not same_origin or request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse(
                    status_code=403, content={"detail": {"code": "CROSS_ORIGIN", "message": "不接受跨站请求"}}
                )
            public = request.url.path == "/api/v2/health" or (
                request.url.path == "/api/v2/session" and request.method == "POST"
            )
            if not public:
                try:
                    session = manager.authenticate(request.cookies.get("lr_session"))
                    request.state.session = session
                    if request.method not in {"GET", "HEAD", "OPTIONS"} and not secrets.compare_digest(
                        request.headers.get("X-CSRF-Token", ""), session["csrf"]
                    ):
                        raise error(403, "CSRF_MISMATCH", "请求验证已失效，请刷新页面")
                except Exception as exc:
                    if hasattr(exc, "status_code"):
                        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
                    raise
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, exc):
        return JSONResponse(status_code=exc.status_code, content={"detail": redact(exc.detail, manager.secrets)})

    @app.exception_handler(RequestValidationError)
    async def bad_request(request, exc):
        return JSONResponse(
            status_code=422, content={"detail": {"code": "INVALID_INPUT", "message": "请求字段或格式不正确"}}
        )

    @app.exception_handler(ValueError)
    async def value_error(request, exc):
        return JSONResponse(
            status_code=422,
            content={"detail": {"code": "INVALID_INPUT", "message": "请求校验未通过，请检查材料与操作状态"}},
        )

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse(status_code=404, content={"detail": {"code": "NOT_FOUND", "message": "请求资源不存在"}})

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse(
            status_code=409, content={"detail": {"code": "CONFLICT", "message": "资源已更新或当前状态不允许操作"}}
        )

    @app.exception_handler(DocFieldError)
    async def bad_document(request, exc):
        return JSONResponse(
            status_code=422, content={"detail": {"code": exc.code, "message": redact(exc.message, manager.secrets)}}
        )

    def own(request, rid):
        return manager.own(request.state.session["id"], rid)

    def session_view(session):
        return {
            "session_id": session["id"],
            "csrf_token": session["csrf"],
            "expires_at": datetime.fromtimestamp(session["expires"], UTC).isoformat(),
        }

    @app.get("/api/v2/health")
    def health():
        return {
            "status": "ok",
            "models_configured": manager.model_ready,
            "tool_models_enabled": bool(runtime and runtime.tool_models_enabled),
            "access_configured": bool(config.access_password.get_secret_value()),
            "max_concurrency": config.max_concurrency,
            "public_origin_configured": config.public_origin is not None,
            "runtime": "test_injected" if executor else "real_sdk",
            "limitations": ["配置完整不等于真实模型联调已通过。", "回放仅供已有运行，真实模型录制待配置。"],
        }

    @app.post("/api/v2/session")
    async def login(request: Request, body: Login):
        address = request.client.host if request.client else "unknown"
        queue = attempts[address]
        while queue and queue[0] < time.monotonic() - 60:
            queue.popleft()
        if len(queue) >= 10:
            raise error(429, "LOGIN_LIMIT", "登录尝试过多，请一分钟后再试")
        queue.append(time.monotonic())
        session, token = manager.login(body.password)
        response = JSONResponse(session_view(session))
        response.set_cookie(
            "lr_session",
            token,
            httponly=True,
            secure=config.secure_cookie,
            samesite="strict",
            max_age=config.session_hours * 3600,
            path="/api/v2",
        )
        return response

    @app.get("/api/v2/session")
    def current_session(request: Request):
        return session_view(request.state.session)

    @app.delete("/api/v2/session")
    async def logout(request: Request):
        session = request.state.session
        manager.sessions.pop(session["token_hash"], None)
        (manager.home / "sessions" / session["id"] / "session.json").unlink(missing_ok=True)
        for run in list(manager.runs.values()):
            if run.owner == session["id"]:
                await manager.cancel(run)
        response = JSONResponse({"logged_out": True})
        response.delete_cookie("lr_session", path="/api/v2")
        return response

    @app.get("/api/v2/budget")
    async def budget():
        return manager.tokens.view(datetime.now(UTC).date().isoformat())

    @app.get("/api/v2/samples")
    def samples():
        items = manager.samples()
        return {"items": items, "count": len(items)}

    @app.post("/api/v2/uploads", status_code=201)
    async def upload(request: Request):
        length = request.headers.get("content-length")
        if length and int(length) > config.upload_bytes + 100_000:
            raise error(413, "UPLOAD_TOO_LARGE", "上传大小超过服务限制")
        async with request.form(max_files=1, max_fields=2, max_part_size=64 * 1024) as form:
            file = form.get("file")
            if not isinstance(file, UploadFile):
                raise error(422, "MISSING_FILE", "请选择一个材料文件或ZIP包")
            try:
                review_date = date.fromisoformat(str(form.get("review_date", "")))
            except ValueError as exc:
                raise error(422, "INVALID_REVIEW_DATE", "请提供有效审核基准日") from exc
            uid = uuid.uuid4().hex
            folder = manager.home / "sessions" / request.state.session["id"] / "uploads" / uid
            folder.mkdir(parents=True, mode=0o700)
            source = folder / "incoming"
            try:
                copied = 0
                with source.open("wb") as stream:
                    while chunk := await file.read(1024 * 1024):
                        copied += len(chunk)
                        if copied > config.upload_bytes:
                            raise error(413, "UPLOAD_TOO_LARGE", "上传大小超过服务限制")
                        stream.write(chunk)
                if not copied:
                    raise ValueError("材料文件不能为空")
                counts = await owned_thread(unpack, source, folder, file.filename or "")
                source.unlink()
                value = {"upload_id": uid, "review_date": review_date.isoformat(), **counts}
                write_json(folder / "upload.json", value)
                return value
            except BaseException as exc:
                shutil.rmtree(folder)
                if isinstance(exc, asyncio.CancelledError):
                    raise
                if hasattr(exc, "status_code"):
                    raise
                message = redact(str(exc), manager.secrets)
                if "Encrypted" in message:
                    message = "不支持加密 PDF，请提供未加密副本"
                if "pages" in message:
                    message = "PDF 必须包含1至100页，单案最多300页"
                if len(message) > 160 or not isinstance(exc, ValueError):
                    message = "材料文件损坏、类型不受支持或超过大小限制"
                raise error(422, "INVALID_MATERIAL", message) from None

    @app.post("/api/v2/runs", status_code=202)
    async def start(request: Request, body: StartRun):
        return manager.view(manager.enqueue(request.state.session["id"], body))

    @app.get("/api/v2/runs")
    async def runs(request: Request):
        items = [manager.view(run) for run in manager.runs.values() if run.owner == request.state.session["id"]]
        return {"items": sorted(items, key=lambda item: item["created_at"], reverse=True), "count": len(items)}

    @app.get("/api/v2/runs/{rid}")
    async def detail(request: Request, rid: str):
        run = own(request, rid)
        await manager.refresh(run)
        return {
            "run": manager.view(run),
            "case": manager.repository(run).detail(run.summary["case_id"]) if run.summary["case_id"] else None,
            "confirmations": [pending.view for pending in run.pending.values() if not pending.used],
            "events_cursor": len(run.events),
        }

    @app.post("/api/v2/runs/{rid}/cancel")
    async def cancel(request: Request, rid: str):
        return await manager.cancel(own(request, rid))

    @app.post("/api/v2/runs/{rid}/retry", status_code=202)
    async def retry(request: Request, rid: str):
        run = own(request, rid)
        if (run.task and not run.task.done()) or run.summary["status"] == "queued":
            raise error(409, "RUN_ACTIVE", "请先结束当前运行再重试")
        return manager.view(manager.enqueue(run.owner, StartRun.model_validate(run.request)))

    @app.post("/api/v2/runs/{rid}/resume", status_code=202)
    async def resume(request: Request, rid: str):
        return manager.view(await manager.resume(request.state.session["id"], rid))

    @app.get("/api/v2/runs/{rid}/events")
    async def events(request: Request, rid: str, after: int = 0, once: bool = False):
        run = own(request, rid)
        try:
            cursor = max(after, int(request.headers.get("Last-Event-ID", "0")))
        except ValueError as exc:
            raise error(422, "INVALID_CURSOR", "事件游标无效") from exc
        if cursor < 0 or cursor > len(run.events):
            raise error(409, "INVALID_CURSOR", "事件游标不属于当前运行")

        async def stream():
            nonlocal cursor
            while True:
                for event in run.events[cursor:]:
                    yield f"id: {event['id']}\nevent: update\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                    cursor = event["id"]
                if (
                    once
                    or run.resetting
                    or request.state.session["token_hash"] not in manager.sessions
                    or request.state.session["expires"] <= time.time()
                    or await request.is_disconnected()
                ):
                    break
                yield ": heartbeat\n\n"
                await asyncio.sleep(0.5)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.post("/api/v2/runs/{rid}/messages")
    async def message(request: Request, rid: str, body: Message):
        run = own(request, rid)
        if not run.officer or not run.task or run.task.done():
            raise error(409, "RUN_NOT_WAITING", "运行已结束或尚未启动")
        run.officer.say(body.message)
        manager.emit(run, "human_message", "审核员已发送补充说明", {"status": "submitted"})
        return {"accepted": True}

    @app.post("/api/v2/runs/{rid}/actions")
    async def action(request: Request, rid: str, body: Action):
        run = own(request, rid)
        await manager.refresh(run)
        pending = manager.challenge(run, body.tool, body.arguments)
        manager.emit(run, "confirmation_required", "请确认本次操作", {"confirmation": pending.view})
        return pending.view

    @app.post("/api/v2/runs/{rid}/confirmations/{iid}")
    async def confirmation(request: Request, rid: str, iid: str, body: Confirm):
        return await manager.confirm(own(request, rid), iid, body)

    @app.get("/api/v2/runs/{rid}/findings")
    def findings(request: Request, rid: str):
        run = own(request, rid)
        items = manager.repository(run).findings(run.summary["case_id"]) if run.summary["case_id"] else []
        return {"items": items, "count": len(items)}

    @app.get("/api/v2/runs/{rid}/documents")
    def documents(request: Request, rid: str):
        return readers.documents(manager, own(request, rid))

    @app.get("/api/v2/runs/{rid}/documents/{doc}/pages/{number}")
    def page(request: Request, rid: str, doc: str, number: int):
        return readers.page(manager, own(request, rid), doc, number)[1]

    @app.get("/api/v2/runs/{rid}/documents/{doc}/pages/{number}/image")
    def page_image(request: Request, rid: str, doc: str, number: int):
        return FileResponse(readers.page(manager, own(request, rid), doc, number)[0])

    @app.get("/api/v2/runs/{rid}/documents/{doc}/fields")
    def fields(request: Request, rid: str, doc: str):
        return readers.fields(manager, own(request, rid), doc)

    @app.get("/api/v2/runs/{rid}/report")
    def report(request: Request, rid: str):
        return readers.report(manager, own(request, rid))

    @app.post("/api/v2/runs/{rid}/report")
    async def draft(request: Request, rid: str, body: DraftReport):
        run = own(request, rid)
        async with run.operation_lock:
            return await generate_draft(run, body)

    async def generate_draft(run, body):
        await manager.refresh(run)
        current = readers.report(manager, run)
        if body.expected_revision is not None and body.expected_revision != current.get("revision"):
            raise error(409, "REPORT_CHANGED", "意见书已更新，请重新载入后编辑摘要")
        args = {"case_id": run.summary["case_id"], "actor": "chief_reviewer", "summary": body.summary}
        result = await owned_thread(
            lambda: AgentReviewService(manager.repository(run)).dispatch(
                "report_draft", args, principal=manager.principal(run), raw_args=args
            )
        )
        if not result.get("ok") and body.refresh_stale and result["error"]["code"] == "E_DEPENDENCY":
            from loanreview.mcp_server.agent_guards import AgentPrincipal
            from loanreview.rules.registry import all_specs

            detail = result["error"].get("details", {})
            stale = detail.get("checks", []) if isinstance(detail, dict) else []
            specs = all_specs()
            for check_id in sorted(stale, key=lambda cid: cid == "C-APR-002"):
                if check_id not in specs:
                    raise error(409, "CHECK_UNAVAILABLE", "检查清单无效，请刷新运行")
                spec = specs[check_id]
                tool = "checks_run" if spec.kind.value == "deterministic" else "semantic_judge"
                params = {
                    "case_id": run.summary["case_id"],
                    "actor": spec.owner_role,
                    "check_ids" if tool == "checks_run" else "check_id": [check_id]
                    if tool == "checks_run"
                    else check_id,
                }
                principal = AgentPrincipal(spec.owner_role, run.summary["case_id"], run.summary["sdk_run_id"])
                updated = await owned_thread(
                    lambda tool=tool, params=params, principal=principal: AgentReviewService(
                        manager.repository(run)
                    ).dispatch(tool, params, principal=principal, raw_args=params)
                )
                manager.emit(
                    run,
                    "tool_result",
                    "审核员请求刷新受影响检查",
                    {
                        "member_name": spec.owner_role,
                        "tool_name": tool,
                        "check_id": check_id,
                        "ok": updated.get("ok"),
                        "code": updated.get("error", {}).get("code"),
                        "source": "web_explicit",
                    },
                )
                if not updated.get("ok"):
                    raise error(409, updated["error"]["code"], updated["error"]["message"])
            if stale:
                result = await owned_thread(
                    lambda: AgentReviewService(manager.repository(run)).dispatch(
                        "report_draft", args, principal=manager.principal(run), raw_args=args
                    )
                )
        if not result.get("ok"):
            raise error(409, result["error"]["code"], result["error"]["message"])
        manager.emit(run, "report_drafted", "审核意见书草稿已生成")
        return readers.report(manager, run)

    @app.get("/api/v2/runs/{rid}/report.html")
    @app.get("/api/v2/runs/{rid}/report.md")
    def download_report(request: Request, rid: str):
        value = readers.report(manager, own(request, rid))
        if not value["available"]:
            raise error(404, "NO_REPORT", "尚未生成意见书")
        markdown = value["report"].markdown
        if request.url.path.endswith(".md"):
            return PlainTextResponse(markdown, headers={"Content-Disposition": 'attachment; filename="review.md"'})
        return HTMLResponse(
            '<!doctype html><meta charset="utf-8"><title>放款审核意见书</title><pre>'
            + html.escape(markdown)
            + "</pre>",
            headers={"Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"},
        )

    from .assets import register_assets
    from .static import mount_workbench

    register_assets(app, manager, own)
    mount_workbench(app, config.static_dir)
    app.add_middleware(RequestBoundary, manager=manager)
    return app
