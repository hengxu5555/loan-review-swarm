"""Bound raw request bytes and keep run directories alive through response delivery."""

from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

from starlette.formparsers import MultiPartException
from starlette.requests import Request
from starlette.responses import JSONResponse


class BodyLimitExceeded(MultiPartException):
    """Multipart parser closes its temporary files for this exception too."""


def origin_tuple(value: str) -> tuple[str, str, int]:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
        or "?" in value
        or "#" in value
        or any(char.isspace() for char in value)
    ):
        raise ValueError("Origin 必须是 http(s)://主机[:端口]，不可含路径或认证信息")
    return parsed.scheme, parsed.hostname.lower(), parsed.port or (443 if parsed.scheme == "https" else 80)


class RequestBoundary:
    def __init__(self, app, *, manager):
        self.app, self.manager = app, manager

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/v2"):
            return await self.app(scope, receive, send)
        request = Request(scope)
        limit = self.manager.config.upload_bytes + 100_000 if scope["path"] == "/api/v2/uploads" else 64 * 1024
        failed = started = False
        received = 0
        run = None

        async def reject(code, message, status):
            response = JSONResponse(
                status_code=status,
                content={"detail": {"code": code, "message": message}},
                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
            )
            await response(scope, receive, send)

        length = request.headers.get("content-length")
        if length is not None:
            try:
                declared = int(length)
                if declared < 0:
                    raise ValueError
            except ValueError:
                return await reject("INVALID_LENGTH", "请求长度无效", 400)
            if declared > limit:
                return await reject("UPLOAD_TOO_LARGE", "请求大小超过服务限制", 413)

        # Count through the entire ASGI response, including FileResponse and SSE.
        # Releasing at call_next() would race Starlette's still-running worker thread.
        parts = scope["path"].split("/")
        if len(parts) >= 5 and parts[3] == "runs" and parts[-1] != "reset":
            try:
                session = self.manager.authenticate(request.cookies.get("lr_session"))
                run = self.manager.own(session["id"], parts[4])
            except Exception as exc:
                if hasattr(exc, "status_code"):
                    return await reject(exc.detail["code"], exc.detail["message"], exc.status_code)
                raise
            run.active_requests += 1
            run.requests_drained.clear()

        async def bounded_receive():
            nonlocal received, failed
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    failed = True
                    raise BodyLimitExceeded("请求大小超过服务限制")
            return message

        async def safe_send(message):
            nonlocal started
            if failed:
                if not started:
                    started = True
                    await reject("UPLOAD_TOO_LARGE", "请求大小超过服务限制", 413)
                return
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, bounded_receive, safe_send)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Never let a parser/transport exception (which may embed credentials)
            # reach Uvicorn's traceback or expose exception text in the response.
            if not started:
                await reject(
                    "UPLOAD_TOO_LARGE" if failed else "REQUEST_FAILED",
                    "请求大小超过服务限制" if failed else "请求未能完成，请刷新后重试",
                    413 if failed else 500,
                )
        finally:
            if run is not None:
                run.active_requests -= 1
                if not run.active_requests:
                    run.requests_drained.set()
