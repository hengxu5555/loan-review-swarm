"""Trusted host-side human responses; this module is never exposed to model tools."""

import asyncio
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class Interaction:
    interaction_id: str
    tool_call_id: str
    tool_name: str
    arguments: dict[str, Any]
    interrupt_id: str | None = None


@dataclass(frozen=True)
class HumanResponse:
    interaction_id: str
    approved: bool
    reviewer: str
    feedback: str = ""


class Officer(Protocol):
    async def confirm(self, request: Interaction) -> HumanResponse: ...

    async def reply(self, state: dict[str, Any]) -> str | None: ...


class QueueOfficer:
    """UI adapters can wait for requests and explicitly respond to the exact id."""

    def __init__(self) -> None:
        self.requests: asyncio.Queue[Interaction] = asyncio.Queue()
        self.messages: asyncio.Queue[str] = asyncio.Queue()
        self.pending: dict[str, asyncio.Future[HumanResponse]] = {}
        self.used: set[str] = set()

    async def confirm(self, request: Interaction) -> HumanResponse:
        iid = request.interaction_id
        if iid in self.pending or iid in self.used:
            raise ValueError("确认交互编号重复")
        future: asyncio.Future[HumanResponse] = asyncio.get_running_loop().create_future()
        self.pending[iid] = future
        await self.requests.put(request)
        try:
            return await future
        finally:
            self.pending.pop(iid, None)
            self.used.add(iid)

    def respond(self, response: HumanResponse) -> None:
        future = self.pending.get(response.interaction_id)
        if future is None or future.done() or type(response.approved) is not bool or not response.reviewer.strip():
            raise ValueError("确认已过期、重复或缺少真实审核员")
        future.set_result(response)

    async def reply(self, state: dict[str, Any]) -> str | None:
        return await self.messages.get()

    def say(self, message: str) -> None:
        if not message.strip():
            raise ValueError("人工回复不能为空")
        self.messages.put_nowait(message)
