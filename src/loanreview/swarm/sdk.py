"""Small adapter over the pinned openJiuwen public runtime APIs."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
from fastmcp import Client
from openjiuwen.agent_teams.paths import reset_task_openjiuwen_home, set_task_openjiuwen_home
from openjiuwen.core.foundation.tool.auth.auth import ToolAuthResult
from openjiuwen.core.foundation.tool.auth.auth_callback import AuthType
from openjiuwen.core.runner import Runner
from openjiuwen.core.runner.callback.events import ToolCallEvents

from loanreview.config import Settings
from loanreview.swarm.control import HUMAN, LEADER, MEMBERS, RunControl
from loanreview.swarm.team_spec import build_team_spec, server_id


class BearerAuth(httpx.Auth):
    def __init__(self, token: str) -> None:
        self._token = token

    def auth_flow(self, request: httpx.Request) -> Any:
        request.headers["Authorization"] = f"Bearer {self._token}"
        yield request


class SDKSession:
    # SDK 0.1.22 selects the last provider, after default header authentication.
    AUTH_PRIORITY = -1000

    def __init__(self, settings: Settings, case_id: str, run_id: str, control: RunControl,
                 tokens: dict[str, str], on_event: Callable[[str, dict[str, Any]], Awaitable[None]]) -> None:
        self.settings = settings
        self.case_id = case_id
        self.run_id = run_id
        self.control = control
        self.home = (settings.var_dir / "swarm_runtime" / run_id).resolve()
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._tokens = tokens
        self._on_event = on_event
        self.agent: Any = None
        self._registered = False
        self.evolution: Any = None

    async def _auth(self, auth_config: Any, **kwargs: Any) -> ToolAuthResult | None:
        # The callback registry is global; lookup is restricted to this run's
        # unforgeable server identities. No bearer appears in serializable specs.
        for member, token in self._tokens.items():
            if (auth_config.tool_id == server_id(self.run_id, member)
                    and auth_config.auth_type == AuthType.HEADER_AND_QUERY):
                return ToolAuthResult(success=True, auth_data={"auth_provider": BearerAuth(token)})
        return None

    async def _event(self, event: Any) -> None:
        await self._on_event(str(event.event_type), dict(event.payload or {}))
        if self.evolution is not None:
            self.evolution.observe(str(event.event_type), dict(event.payload or {}))

    async def start(self) -> None:
        if set(self._tokens) != set(MEMBERS) or len(set(self._tokens.values())) != len(MEMBERS):
            raise ValueError("每个成员必须拥有独立能力凭据")
        # Verify actual authenticated MCP access, rather than assuming an HTTP
        # health endpoint implies a functioning MCP transport.
        for member in MEMBERS:
            async with Client(self.settings.mcp_url, auth=self._tokens[member], timeout=10) as client:
                await client.call_tool("case_overview", {"case_id": self.case_id})
        await Runner.callback_framework.register(ToolCallEvents.TOOL_AUTH, self._auth, priority=self.AUTH_PRIORITY)
        self._registered = True
        home = set_task_openjiuwen_home(str(self.home))
        try:
            if self.settings.skill_evolution_enabled:
                from loanreview.swarm.evolution import EvolutionBridge

                self.evolution = EvolutionBridge(self.settings, self.home, self.control)
            spec = build_team_spec(
                case_id=self.case_id, run_id=self.run_id, api_base=self.settings.llm_api_base,
                api_key=self.settings.llm_api_key.get_secret_value(), model_name=self.settings.llm_model_main,
                mcp_url=self.settings.mcp_url, var_dir=self.home, control=self.control,
                provider=self.settings.llm_provider,
                evolution_rail=self.evolution.rail if self.evolution is not None else None,
            )
            self.agent = spec.build()
            self.agent.add_event_listener(self._event)
        finally:
            reset_task_openjiuwen_home(home)

    async def stream(self, query: str) -> AsyncIterator[Any]:
        home = set_task_openjiuwen_home(str(self.home))
        try:
            async for chunk in self.agent.stream({"query": query}):
                payload = getattr(chunk, "payload", None)
                if (self.evolution is not None and isinstance(payload, dict)
                        and payload.get("event_type") in {"team.idle", "team.completed"}):
                    await self.evolution.generate_pending()
                yield chunk
        finally:
            reset_task_openjiuwen_home(home)

    async def say(self, message: str) -> bool:
        home = set_task_openjiuwen_home(str(self.home))
        try:
            result = await self.agent.human_agent_say(message, to=LEADER, sender=HUMAN)
            return bool(result.ok)
        finally:
            reset_task_openjiuwen_home(home)

    async def close(self) -> None:
        home = set_task_openjiuwen_home(str(self.home))
        try:
            if self.agent is not None:
                self.agent.remove_event_listener(self._event)
                try:
                    await self.agent.destroy_team(force=True)
                finally:
                    # destroy_team can fail before the SDK's first stream has
                    # initialized its DB; still release the built harness.
                    await self.agent.harness.dispose()
        finally:
            reset_task_openjiuwen_home(home)
            if self._registered:
                await Runner.callback_framework.unregister(ToolCallEvents.TOOL_AUTH, self._auth)
                self._registered = False
            self._tokens.clear()
            for member in MEMBERS:
                await Runner.resource_mgr.remove_mcp_server(server_id=server_id(self.run_id, member),
                                                           ignore_exception=True)


def prompt(name: str) -> str:
    return (Path(__file__).parent / "prompts" / f"{name}.md").read_text(encoding="utf-8")
