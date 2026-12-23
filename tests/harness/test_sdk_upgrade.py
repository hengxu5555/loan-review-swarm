"""FIN-T10–12: fixed SDK boundaries exercised without external models."""

from types import SimpleNamespace

import pytest


def test_all_team_agents_disable_native_image_probe(tmp_path):
    from loanreview.harness.settings import ModelAlias, Settings
    from loanreview.harness.team_spec import build_team_spec

    alias = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="synthetic-only", model="offline")
    settings = Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias)
    spec = build_team_spec("synthetic", settings, var_dir=tmp_path, run_id="upgrade-test")
    assert all(agent.enable_read_image_multimodal is False for agent in spec.agents.values())
    assert all(agent.sys_operation is None and agent.enable_sys_operation is False for agent in spec.agents.values())


@pytest.mark.parametrize("persist_allow", [True, False, None])
async def test_new_remember_confirmation_payload_still_requires_fresh_authorization(persist_allow):
    from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall
    from openjiuwen.harness.rails.interrupt.interrupt_base import ApproveResult, InterruptResult, RejectResult

    from loanreview.harness.confirmation import ConfirmationBroker, StrictConfirmInterruptRail

    issued = []

    def issue(*args):
        issued.append(args)
        return "synthetic-nonce"

    rail = StrictConfirmInterruptRail(ConfirmationBroker("test-run", "chief_reviewer", issue, lambda *args: "sha"))
    call = ToolCall(id="call-1", type="function", name="mcp_lr_report_finalize", arguments='{"case_id":"synthetic"}')
    assert isinstance(await rail.resolve_interrupt(SimpleNamespace(), call, None), InterruptResult)
    reply = {"approved": True, "auto_confirm": True, "persist_allow": persist_allow}
    assert isinstance(await rail.resolve_interrupt(SimpleNamespace(), call, reply), ApproveResult)
    assert isinstance(await rail.resolve_interrupt(SimpleNamespace(), call, reply), RejectResult)
    fresh = call.model_copy(update={"id": "call-2"})
    assert isinstance(await rail.resolve_interrupt(SimpleNamespace(), fresh, None, {call.name: True}), InterruptResult)
    assert len(issued) == 1


async def test_actual_sdk_auth_selection_keeps_scoped_provider():
    from openjiuwen.core.foundation.tool.auth.auth import ToolAuthConfig
    from openjiuwen.core.foundation.tool.auth.auth_callback import AuthType
    from openjiuwen.core.foundation.tool.mcp.client.streamable_http_client import StreamableHttpClient
    from openjiuwen.core.runner import Runner
    from openjiuwen.core.runner.callback.events import ToolCallEvents

    from loanreview.harness.confirmation import ConfirmationAuth
    from loanreview.harness.roles import ROLE_IDS
    from loanreview.harness.settings import ModelAlias, Settings
    from loanreview.harness.team_spec import server_id
    from loanreview.harness.transport import RoleTransport

    alias = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="synthetic-only", model="offline")
    settings = Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias)
    runtime = RoleTransport("upgrade-test", settings, {role: "synthetic-" + role for role in ROLE_IDS})
    await runtime.register()
    try:
        results = await Runner.callback_framework.trigger(
            ToolCallEvents.TOOL_AUTH,
            auth_config=ToolAuthConfig(
                auth_type=AuthType.HEADER_AND_QUERY,
                config={"auth_headers": {}, "auth_query_params": {}},
                tool_type="lr",
                tool_id=server_id("upgrade-test", "chief_reviewer"),
            ),
        )
        assert isinstance(StreamableHttpClient._extract_auth_provider(results), ConfirmationAuth)
    finally:
        await runtime.close()


def test_sdk_interrupt_id_is_preserved_and_addressed_exactly():
    from openjiuwen.core.single_agent.interrupt.state import PendingInterrupt, match_answers

    from loanreview.harness.officer import HumanResponse
    from loanreview.harness.run_case import _interaction, _resume_input

    request = _interaction({"payload": {"id": "tool-call-1", "value": {
        "interrupt_id": "interrupt-first",
        "tool_call_id": "tool-call-1",
        "tool_name": "mcp_lr_report_finalize",
        "tool_args": {"case_id": "synthetic"},
    }}})
    assert request.interaction_id == "interrupt-first"
    resume = _resume_input(request, HumanResponse(request.interaction_id, True, "synthetic-officer"))
    accepted = match_answers(resume, [PendingInterrupt("interrupt-first", "tool-call-1", "confirm")])
    assert accepted.answers == {"interrupt-first": {"approved": True, "feedback": ""}}
    stale = match_answers(resume, [PendingInterrupt("interrupt-next", "tool-call-1", "confirm")])
    assert stale.answers == {} and stale.unmatched == ["interrupt-first"]


async def test_concurrent_run_callbacks_keep_bearers_separate_after_peer_closes():
    import httpx
    from openjiuwen.core.foundation.tool.auth.auth import ToolAuthConfig
    from openjiuwen.core.foundation.tool.auth.auth_callback import AuthType
    from openjiuwen.core.foundation.tool.mcp.client.streamable_http_client import StreamableHttpClient
    from openjiuwen.core.runner import Runner
    from openjiuwen.core.runner.callback.events import ToolCallEvents

    from loanreview.harness.roles import ROLE_IDS
    from loanreview.harness.settings import ModelAlias, Settings
    from loanreview.harness.team_spec import server_id
    from loanreview.harness.transport import RoleTransport

    alias = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="synthetic-only", model="offline")
    settings = [Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias, LR_MCP_PORT=port)
                for port in (18765, 18766)]
    runtimes = [RoleTransport(f"parallel-{i}", config, {role: f"synthetic-{i}-{role}" for role in ROLE_IDS})
                for i, config in enumerate(settings)]

    async def assert_own_provider(index, role):
        results = await Runner.callback_framework.trigger(
            ToolCallEvents.TOOL_AUTH,
            auth_config=ToolAuthConfig(
                auth_type=AuthType.HEADER_AND_QUERY,
                config={"auth_headers": {}, "auth_query_params": {}},
                tool_type="lr", tool_id=server_id(f"parallel-{index}", role),
            ),
        )
        provider = StreamableHttpClient._extract_auth_provider(results)
        request = httpx.Request("POST", settings[index].mcp_url(role), json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "case_overview", "arguments": {}},
        })
        authorized = next(provider.auth_flow(request))
        assert authorized.headers["Authorization"] == f"Bearer synthetic-{index}-{role}"
        assert authorized.url.port == settings[index].mcp_port

    try:
        for runtime in runtimes:
            await runtime.register()
        for index in range(2):
            for role in ROLE_IDS:
                await assert_own_provider(index, role)
        await runtimes[0].close()
        for role in ROLE_IDS:
            await assert_own_provider(1, role)
    finally:
        for runtime in runtimes:
            await runtime.close()
