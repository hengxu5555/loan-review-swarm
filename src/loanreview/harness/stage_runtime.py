"""Host-selected, revocable role stages for one continuous DeepAgent context."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlparse

from fastmcp import Client
from openjiuwen.core.foundation.tool import Tool, ToolCard
from openjiuwen.harness.schema.deep_agent_spec import register_rail_provider

from loanreview.harness.confirmation import ConfirmationAuth, ConfirmationBroker
from loanreview.harness.guard import RoleGuard
from loanreview.harness.roles import load_all
from loanreview.harness.settings import Settings
from loanreview.mcp_server.agent_service import _lock
from loanreview.store.agent_store import issue_agent_stage_token, revoke_agent_tokens
from loanreview.store.repository import Repository
from loanreview.swarm.control import RunControl


class StageTool(Tool):  # type: ignore[misc]
    """Old instances cannot survive stage rotation, even outside the SDK registry."""

    def __init__(self, runtime: StageRuntime, definition: Any):
        name = definition.name
        super().__init__(ToolCard(id=f"mcp_lr_{name}", name=f"mcp_lr_{name}",
                                 description=definition.description or "", input_params=definition.inputSchema,
                                 parallel_safe=False, idempotent=False))
        self.runtime, self.generation, self.role, self.name = runtime, runtime.generation, runtime.role, name

    async def invoke(self, inputs: dict[str, Any], **kwargs: Any) -> dict[str, str]:
        runtime = self.runtime
        async with runtime.lock:
            if runtime.control.usage_checkpoint is not None:
                runtime.control.usage_checkpoint()
            if (runtime.role != self.role or runtime.generation != self.generation or not runtime.token
                    or runtime.control.closed or runtime.control.failed.is_set()
                    or inputs.get("actor", self.role) != self.role
                    or inputs.get("case_id", runtime.case_id) != runtime.case_id
                    or self.role is None or self.name not in load_all()[self.role].tools):
                raise PermissionError("旧阶段工具、越案或角色冒用已拒绝")
            try:
                async with Client(runtime.url, auth=runtime.auth, timeout=60) as client:
                    result = await client.call_tool(self.name, inputs, raise_on_error=False)
                if not isinstance(result.data, dict):
                    raise ValueError("MCP返回格式无效")
                return {"result": json.dumps(result.data, ensure_ascii=False, allow_nan=False)}
            except Exception:
                runtime.control.fail("当前阶段MCP调用失败")
                raise RuntimeError("当前阶段MCP调用失败；未执行脚本回退") from None

    async def stream(self, inputs: dict[str, Any], **kwargs: Any) -> AsyncIterator[dict[str, str]]:
        yield await self.invoke(inputs, **kwargs)

    def render_for_llm(self, output: Any) -> str:
        return str(output["result"])


class StageGuard(RoleGuard):
    def __init__(self, runtime: StageRuntime, trajectory: Any):
        super().__init__("", load_all(), runtime.control, [], trajectory, single_mode=True)
        self.runtime = runtime

    async def before_model_call(self, ctx: Any) -> None:
        self.member = self.runtime.role or ""
        card = self.cards.get(self.member)
        if card is None:
            self.control.fail("尚未授权任何角色阶段")
        elif getattr(ctx.inputs, "react_iteration", 0) >= card.max_iterations:
            self.control.fail("当前阶段达到角色轮数上限")
        await super().before_model_call(ctx)
        if ctx.inputs.tools is not None:
            allowed = {f"mcp_lr_{name}" for name in card.tools} if card else set()
            ctx.inputs.tools = [tool for tool in ctx.inputs.tools
                                if (tool.get("name", tool.get("function", {}).get("name", ""))
                                    if isinstance(tool, dict) else getattr(tool, "name", "")) in allowed]

    async def before_tool_call(self, ctx: Any) -> None:
        self.member = self.runtime.role or ""
        await super().before_tool_call(ctx)


def register_stage_guard() -> None:
    def factory(params: dict[str, Any], context: Any) -> StageGuard:
        return StageGuard(context.extras["loanreview_stage_runtime"], context.extras.get("loanreview_trajectory"))
    register_rail_provider("loanreview.stage_guard", factory)


class StageRuntime:
    def __init__(self, repo: Repository, case_id: str, run_id: str, settings: Settings,
                 control: RunControl, *, issuer: Any, snapshotter: Any):
        self.repo, self.case_id, self.run_id, self.settings = repo, case_id, run_id, settings
        self.control = control
        self.confirmation = ConfirmationBroker(run_id, "chief_reviewer", issuer, snapshotter)
        self.role: str | None = None
        self.generation = 0
        self.closed = False
        self.token = ""
        self.lock = asyncio.Lock()
        self.mounted: list[str] = []
        self.agent: Any = None

    @property
    def url(self) -> str:
        if self.role is None:
            raise ValueError("没有有效阶段")
        return self.settings.mcp_url(self.role)

    @property
    def auth(self) -> ConfirmationAuth:
        return ConfirmationAuth(self.token, self.confirmation, urlparse(self.url).path)

    async def register(self) -> None:
        # Direct MCP transports are created only after host stage authorization.
        return

    async def activate(self, role: str, agent: Any) -> None:
        if role not in load_all():
            raise ValueError("宿主阶段角色无效")
        async with self.lock:
            if self.control.usage_checkpoint is not None:
                self.control.usage_checkpoint()
            if self.closed or self.control.closed or self.control.failed.is_set():
                raise ValueError("运行已停止")
            self.role, self.token = None, ""
            if self.agent is not None:
                for name in self.mounted:
                    self.agent.ability_manager.remove_ability(name)
            self.mounted.clear()
            self.generation += 1
            token = await asyncio.to_thread(issue_agent_stage_token, self.repo, self.run_id, role)
            self.role, self.token, self.agent = role, token, agent
            try:
                async with Client(self.url, auth=self.auth, timeout=30) as client:
                    definitions = await client.list_tools()
                if {tool.name for tool in definitions} != set(load_all()[role].tools):
                    raise ValueError("阶段MCP可见工具不匹配角色卡")
                for definition in definitions:
                    tool = StageTool(self, definition)
                    if not agent.ability_manager.add_ability(tool.card, tool).added:
                        raise ValueError("阶段工具替换失败")
                    self.mounted.append(tool.card.name)
            except Exception:
                self.control.fail("阶段授权或工具加载失败")
                raise RuntimeError("阶段授权或工具加载失败") from None

    async def close(self) -> None:
        async with self.lock:
            self.closed = True
            self.role, self.token = None, ""
            self.generation += 1
            if self.agent is not None:
                for name in self.mounted:
                    self.agent.ability_manager.remove_ability(name)
            self.mounted.clear()
            self.confirmation.close()
            def revoke() -> None:
                with _lock(self.repo, self.case_id):
                    revoke_agent_tokens(self.repo, self.run_id)
            await asyncio.to_thread(revoke)
