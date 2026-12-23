"""Offline document example validation; no MCP server or model is invoked."""

import importlib.util
from pathlib import Path

import httpx
import pytest


def bindings_class():
    spec = importlib.util.spec_from_file_location("community_binding", Path(__file__).with_name("role_mcp_binding.py"))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value.RoleBindings


async def test_two_runs_namespace_roles_without_serializing_credentials():
    from openjiuwen.core.foundation.tool.auth.auth import ToolAuthConfig
    from openjiuwen.core.foundation.tool.auth.auth_callback import AuthType
    from openjiuwen.core.foundation.tool.mcp.client.streamable_http_client import StreamableHttpClient
    from openjiuwen.core.runner import Runner
    from openjiuwen.core.runner.callback.events import ToolCallEvents

    cls = bindings_class()
    first = cls("first", "http://127.0.0.1:18765", {"reader": "synthetic-a", "reviewer": "synthetic-b"})
    second = cls("second", "http://127.0.0.1:18766", {"reader": "synthetic-c", "reviewer": "synthetic-d"})
    await first.register()
    await second.register()
    try:
        for binding, token in ((first, "synthetic-a"), (second, "synthetic-c")):
            config = binding.specs["reader"]
            assert token not in config.model_dump_json()
            results = await Runner.callback_framework.trigger(ToolCallEvents.TOOL_AUTH, auth_config=ToolAuthConfig(
                auth_type=AuthType.HEADER_AND_QUERY, config={"auth_headers": {}, "auth_query_params": {}},
                tool_type="review", tool_id=config.server_id,
            ))
            provider = StreamableHttpClient._extract_auth_provider(results)
            request = next(provider.auth_flow(httpx.Request("POST", config.server_path)))
            assert request.headers["Authorization"] == f"Bearer {token}"
            with pytest.raises(ValueError):
                next(provider.auth_flow(httpx.Request("POST", "http://127.0.0.1:9999/r/reader/mcp")))
            with pytest.raises(ValueError):
                next(provider.auth_flow(httpx.Request("POST", config.server_path.replace("reader", "reviewer"))))
    finally:
        await first.close()
        await second.close()
