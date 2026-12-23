"""TL-R9/ORC-R4: 25 typed tools with role visibility and live capability checks."""

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastmcp import FastMCP
from fastmcp.server.auth.auth import AccessToken, TokenVerifier
from fastmcp.server.dependencies import get_access_token, get_http_request
from fastmcp.tools.base import Tool, ToolResult
from pydantic import Field

from loanreview.mcp_server.agent_guards import AgentPrincipal, role_tools
from loanreview.mcp_server.agent_service import AgentReviewService, _lock
from loanreview.mcp_server.envelope import error
from loanreview.schemas.tool_io import TOOL_INPUTS
from loanreview.store.agent_store import resolve_agent_token
from loanreview.store.repository import Repository

ConfirmationProvider = Callable[[str, dict[str, Any]], str | None]


class DispatchTool(Tool):
    operation: Callable[[dict[str, Any]], dict[str, Any]] = Field(exclude=True)

    async def run(self, arguments: dict[str, Any]) -> ToolResult:
        return self.convert_result(await asyncio.to_thread(self.operation, arguments))


def build_server(
    repo: Repository,
    role: str | None = None,
    principal: AgentPrincipal | None = None,
    confirmation: ConfirmationProvider | None = None,
) -> FastMCP:
    visible = set(TOOL_INPUTS) if role is None else role_tools(role)
    if principal is not None and role is not None and principal.actor != role:
        raise ValueError("静态身份与角色端点不一致")

    class Verifier(TokenVerifier):
        async def verify_token(self, token: str) -> AccessToken | None:
            actor = resolve_agent_token(repo, token)
            if actor is None or (role is not None and actor.actor != role):
                return None
            return AccessToken(
                token=token, client_id=actor.actor, scopes=[f"case:{actor.case_id}", f"run:{actor.run_id}"]
            )

    server = FastMCP("lr", auth=Verifier() if principal is None else None)
    descriptions = json.loads((Path(__file__).parent / "tool_descriptions.json").read_text(encoding="utf-8"))
    service = AgentReviewService(repo)

    def operation(name: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
        def dispatch(args: dict[str, Any]) -> dict[str, Any]:
            actor = principal
            if actor is None:
                access = get_access_token()
                actor = resolve_agent_token(repo, access.token) if access is not None else None
            if actor is None or (role is not None and role != actor.actor):
                return error("E_ACTOR", "运行身份已失效或与端点不符", "请重新启动本案运行并使用分配的角色凭据。")
            nonce, raw_args = None, args
            if principal is None:
                try:
                    request = get_http_request()
                    # Match the original HTTP call, before default arguments
                    # or model validation can change its approval hash.
                    if getattr(request.state, "lr_tool_name", None) == name:
                        captured = getattr(request.state, "lr_raw_args", None)
                        if isinstance(captured, dict):
                            raw_args = captured
                            nonce = request.headers.get("X-LR-Confirmation")
                except RuntimeError:
                    pass
            elif confirmation is not None:
                nonce = confirmation(name, args)
            with _lock(repo, actor.case_id):
                # The first lookup identifies the gate only. A queued request
                # may outlive a host stage rotation, so revalidate under the
                # same process lock that revokes/reissues the lease.
                if principal is None:
                    access = get_access_token()
                    current = resolve_agent_token(repo, access.token) if access is not None else None
                    if current != actor or current is None:
                        return error("E_ACTOR", "角色阶段凭据已失效", "旧阶段请求不能在新阶段继续执行。")
                return service.dispatch(name, args, principal=actor, confirmation_nonce=nonce, raw_args=raw_args)

        return dispatch

    for name, schema in TOOL_INPUTS.items():
        if name in visible:
            server.add_tool(
                DispatchTool(
                    name=name,
                    description=descriptions[name],
                    parameters=schema.model_json_schema(),
                    operation=operation(name),
                )
            )
    return server
