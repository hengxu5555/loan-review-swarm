"""ORC-T1 S6: real SDK stream loop with a deterministic coordination stub.

No model, MCP connection, or WorkSwarm UI is exercised by this offline probe.
"""

import asyncio
import json
import sys
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any


async def probe() -> dict[str, Any]:
    from openjiuwen.agent_teams.agent.stream_controller import StreamController
    from openjiuwen.agent_teams.agent.team_agent import TeamAgent
    from openjiuwen.agent_teams.schema.team import TeamRole

    blueprint = SimpleNamespace(member_name="chief_reviewer", role=TeamRole.LEADER)
    state = SimpleNamespace(pending_user_query="")
    controller = StreamController(blueprint_getter=lambda: blueprint, state=state, resources=SimpleNamespace(),
                                  status_updater=lambda _: None, execution_updater=lambda _: None)
    finalized: list[bool] = []

    async def start(*args: Any) -> None:
        controller.emit_team_idle({"chief_reviewer": "ready"})

    async def noop(*args: Any) -> None:
        return None

    async def finish() -> None:
        finalized.append(True)

    coordination = SimpleNamespace(start=start, enqueue_user_input=noop, enqueue_initial_mailbox_poll=noop,
                                   enqueue_initial_task_poll=noop, finalize_round=finish)
    host = SimpleNamespace(_member_name=lambda: "chief_reviewer", role=TeamRole.LEADER,
                           _stream_controller=controller, _state=state, _initial_leader_route_payloads=lambda _: None,
                           _observability_execution_scope=lambda _: nullcontext(), _coordination=coordination)
    host._prepare_initial_input = lambda inputs: TeamAgent._prepare_initial_input(host, inputs)
    host._consume_stream_queue = lambda: TeamAgent._consume_stream_queue(host)
    stream = TeamAgent.stream(host, {"query": "offline probe"})
    first = await anext(stream)
    waiting = asyncio.create_task(anext(stream))
    await asyncio.sleep(0)
    idle_stays_open = not waiting.done()
    controller.emit_completion_and_close(6, 6)
    second = await waiting
    ended = False
    try:
        await anext(stream)
    except StopAsyncIteration:
        ended = True
    return {"backend": "explicit_coordination_stub", "idle_stays_open": idle_stays_open,
            "completion_closes_stream": ended, "finally_ran": bool(finalized),
            "events": [first.model_dump(mode="json"), second.model_dump(mode="json")]}


if __name__ == "__main__":
    sys.stdout.write(json.dumps(asyncio.run(probe()), ensure_ascii=False, indent=2) + "\n")
