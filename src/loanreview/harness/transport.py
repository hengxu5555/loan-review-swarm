"""ORC-R4.1/R3.3: run/role scoped bearer and per-call confirmation transport."""

from typing import Any
from urllib.parse import urlparse

from openjiuwen.core.foundation.tool.auth.auth import ToolAuthResult
from openjiuwen.core.foundation.tool.auth.auth_callback import AuthType
from openjiuwen.core.runner import Runner
from openjiuwen.core.runner.callback.events import ToolCallEvents

from loanreview.harness.confirmation import ConfirmationAuth, ConfirmationBroker, Issuer, Snapshotter
from loanreview.harness.roles import load_all
from loanreview.harness.settings import Settings
from loanreview.harness.team_spec import server_id


class RoleTransport:
    # SDK 0.1.22 selects the last successful provider. Run after its default
    # header callback so the scoped bearer and one-use confirmation survive.
    AUTH_PRIORITY = -1000

    def __init__(self, run_id: str, settings: Settings, tokens: dict[str, str], issuer: Issuer | None = None,
                 snapshotter: Snapshotter | None = None) -> None:
        if (set(tokens) != set(load_all()) or len(set(tokens.values())) != len(tokens)
                or any(not t for t in tokens.values())):
            raise ValueError("每个角色必须有独立运行凭据")
        self.run_id = run_id
        self.confirmation = ConfirmationBroker(run_id, "chief_reviewer", issuer, snapshotter)
        self._brokers = {role: self.confirmation if role == "chief_reviewer" else ConfirmationBroker(run_id, role)
                         for role in tokens}
        self._providers = {server_id(run_id, role): ConfirmationAuth(
            token, self._brokers[role], urlparse(settings.mcp_url(role)).path) for role, token in tokens.items()}
        self._registered = False

    async def auth(self, auth_config: Any, **kwargs: Any) -> ToolAuthResult | None:
        provider = self._providers.get(auth_config.tool_id)
        if auth_config.auth_type == AuthType.HEADER_AND_QUERY and provider is not None:
            return ToolAuthResult(success=True, auth_data={"auth_provider": provider})
        return None

    async def register(self) -> None:
        if not self._registered:
            await Runner.callback_framework.register(ToolCallEvents.TOOL_AUTH, self.auth, priority=self.AUTH_PRIORITY)
            self._registered = True

    async def close(self) -> None:
        if self._registered:
            await Runner.callback_framework.unregister(ToolCallEvents.TOOL_AUTH, self.auth)
            self._registered = False
        for broker in self._brokers.values():
            broker.close()
        for identity in self._providers:
            await Runner.resource_mgr.remove_mcp_server(server_id=identity, ignore_exception=True)
        self._providers.clear()
