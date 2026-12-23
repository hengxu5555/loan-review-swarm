"""Portable role-scoped SDK 0.1.22 MCP example; only the host holds bearer tokens."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx
from openjiuwen.core.foundation.tool import McpServerConfig
from openjiuwen.core.foundation.tool.auth.auth import ToolAuthResult
from openjiuwen.core.foundation.tool.auth.auth_callback import AuthType
from openjiuwen.core.runner import Runner
from openjiuwen.core.runner.callback.events import ToolCallEvents


class EndpointBearer(httpx.Auth):
    def __init__(self, endpoint: str, bearer: str):
        self._endpoint = httpx.URL(endpoint)
        self._bearer = bearer

    def auth_flow(self, request: httpx.Request):
        if (request.url.scheme, request.url.host, request.url.port, request.url.path.rstrip("/")) != (
            self._endpoint.scheme, self._endpoint.host, self._endpoint.port, self._endpoint.path.rstrip("/")
        ):
            raise ValueError("MCP endpoint is not the host-approved role endpoint")
        request.headers["Authorization"] = f"Bearer {self._bearer}"
        yield request


class RoleBindings:
    """One instance per run; models never choose server IDs, endpoints or tokens."""

    def __init__(self, run_id: str, base_url: str, tokens: dict[str, str]):
        if not run_id or not tokens or len(set(tokens.values())) != len(tokens) or any(not x for x in tokens.values()):
            raise ValueError("Require a run and distinct nonempty role capabilities")
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path not in {"", "/"}:
            raise ValueError("Require a trusted HTTP(S) service origin")
        self.specs: dict[str, McpServerConfig] = {}
        self.providers: dict[str, EndpointBearer] = {}
        for role, token in tokens.items():
            if not role.replace("_", "").isalnum():
                raise ValueError("Role names must be fixed identifiers")
            identity = f"review:{run_id}:{role}"
            endpoint = f"{base_url.rstrip('/')}/r/{role}/mcp"
            self.specs[role] = McpServerConfig(
                server_name="review", server_id=identity, server_path=endpoint,
                client_type="streamable-http", auth_headers={}, auth_query_params={},
            )
            self.providers[identity] = EndpointBearer(endpoint, token)

    async def auth(self, auth_config: Any, **kwargs: Any) -> ToolAuthResult | None:
        provider = self.providers.get(auth_config.tool_id)
        if auth_config.auth_type == AuthType.HEADER_AND_QUERY and provider is not None:
            return ToolAuthResult(success=True, auth_data={"auth_provider": provider})
        return None

    async def register(self) -> None:
        # 0.1.22 picks the last successful auth provider, so run after its default callback.
        await Runner.callback_framework.register(ToolCallEvents.TOOL_AUTH, self.auth, priority=-1000)

    async def close(self) -> None:
        await Runner.callback_framework.unregister(ToolCallEvents.TOOL_AUTH, self.auth)
        for identity in self.providers:
            await Runner.resource_mgr.remove_mcp_server(server_id=identity, ignore_exception=True)
        self.providers.clear()
