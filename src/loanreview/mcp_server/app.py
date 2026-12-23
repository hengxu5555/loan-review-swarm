"""TL-T15: authenticated role HTTP endpoints with bounded raw-call capture."""

import json
import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import BaseRoute, Mount, Route
from starlette.types import ASGIApp, Receive, Scope, Send

from loanreview.harness.roles import load_all
from loanreview.mcp_server.agent_server import build_server
from loanreview.store.repository import Repository


class RawCallMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > 1024 * 1024:
                await JSONResponse({"error": "MCP request exceeds 1 MiB"}, status_code=413)(scope, receive, send)
                return
            if not message.get("more_body", False):
                break
        try:
            value = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            value = None
        if isinstance(value, dict) and value.get("method") == "tools/call":
            params = value.get("params", {})
            if isinstance(params, dict) and isinstance(params.get("arguments", {}), dict):
                state = scope.setdefault("state", {})
                state["lr_tool_name"] = params.get("name")
                state["lr_raw_args"] = params.get("arguments", {})
        replayed = False

        async def replay() -> Any:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def build_http_app(repo: Repository) -> Starlette:
    children = {role: build_server(repo, role=role).http_app(path="/mcp") for role in load_all()}
    main = build_server(repo).http_app(path="/mcp")

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            for child in [*children.values(), main]:
                await stack.enter_async_context(child.router.lifespan_context(child))
            yield

    async def health(request: Any) -> JSONResponse:
        return JSONResponse({"ok": True, "service": "lr", "pid": os.getpid()})

    routes: list[BaseRoute] = [Route("/health", health)]
    routes.extend(Mount(f"/r/{role}", app=RawCallMiddleware(child)) for role, child in children.items())
    routes.append(Mount("/", app=RawCallMiddleware(main)))
    return Starlette(routes=routes, lifespan=lifespan)
