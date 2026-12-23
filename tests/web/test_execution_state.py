"""Awaiting human work and an actively running SDK are different UI states."""

import asyncio
import time

from fastapi.testclient import TestClient

from loanreview.harness.run_case import RunResult
from loanreview.web.app import create_app

from .test_core import configuration, login, request_run, wait_for


def test_active_waiter_finished_waiter_and_cancelled_queue_are_distinguishable(tmp_path):
    gate = asyncio.Event()

    async def waiter(context):
        context.record.summary["status"] = "awaiting_human"
        context.manager.save(context.record)
        await gate.wait()
        return RunResult("awaiting_human", context.case_id)

    app = create_app(configuration(tmp_path, max_concurrency=1), runtime=None, executor=waiter)
    with TestClient(app) as client:
        csrf = login(client)
        first = request_run(client, csrf).json()["id"]
        active = wait_for(client, first, {"awaiting_human"})["run"]
        assert active["execution_active"] is True
        second = request_run(client, csrf).json()
        assert second["status"] == "queued" and second["execution_active"] is True
        cancelled = client.post(f"/api/v2/runs/{second['id']}/cancel", headers=csrf).json()
        assert cancelled["execution_active"] is False and cancelled["finished_at"]
        client.portal.call(gate.set)
        for _ in range(100):
            ended = client.get(f"/api/v2/runs/{first}").json()["run"]
            if ended.get("finished_at"):
                break
            time.sleep(0.01)
        assert ended["status"] == "awaiting_human"
        assert ended["execution_active"] is False and ended["finished_at"]
