"""Offline protocol tests for the opt-in real-model observation driver."""

import asyncio

import httpx
import pytest

from deploy.web_stability import cycle, measure


@pytest.mark.parametrize("schedule, maximum", [("round-robin", 1), ("parallel", 3)])
def test_schedule_preserves_independent_sessions_and_declares_concurrency(tmp_path, monkeypatch, schedule, maximum):
    import deploy.web_stability as driver

    logins, active, peak = 0, 0, 0
    started, finished = [], []

    def handler(request):
        nonlocal logins
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"runtime": "test_injected"})
        logins += 1
        return httpx.Response(
            200,
            json={"csrf_token": f"csrf-{logins}"},
            headers={"set-cookie": f"lr_session=session-{logins}; Path=/"},
        )

    original = httpx.AsyncClient
    monkeypatch.setattr(
        driver.httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(handler))
    )

    async def complete(client, headers, **kwargs):
        nonlocal active, peak
        session = client.cookies["lr_session"]
        assert headers["X-CSRF-Token"] == "csrf-" + session.removeprefix("session-")
        started.append(session)
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.02)
        finished.append(session)
        active -= 1
        return {"run_id": session, "status": "finalized_then_reset"}

    monkeypatch.setattr(driver, "cycle", complete)
    result = asyncio.run(
        measure(
            "http://local",
            tmp_path / schedule,
            duration_s=0.01,
            interval_s=0.01,
            scripted=True,
            schedule=schedule,
        )
    )
    assert logins == 3 and peak == maximum
    assert started == finished == ["session-1", "session-2", "session-3"]
    assert result["schedule"] == schedule and result["cycle_timeout_seconds"] == 90
    assert result["status"] == "passed" and result["cycles"] == 3
    assert any("不是严格硬中断" in item for item in result["limitations"])
    assert any("三独立会话逐案轮流" in item for item in result["limitations"])


def test_round_robin_stops_before_next_chargeable_run_after_observation_failure(tmp_path, monkeypatch):
    import deploy.web_stability as driver

    def handler(request):
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"runtime": "real_sdk", "models_configured": True})
        return httpx.Response(200, json={"csrf_token": "synthetic-csrf"})

    original = httpx.AsyncClient
    monkeypatch.setattr(
        driver.httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(handler))
    )
    calls = []

    async def failed(*args, **kwargs):
        calls.append(kwargs)
        raise TimeoutError("observation failed")

    monkeypatch.setattr(driver, "cycle", failed)
    result = asyncio.run(
        measure(
            "http://local",
            tmp_path / "real-failure",
            duration_s=1,
            interval_s=0.01,
            scripted=False,
            schedule="round-robin",
        )
    )
    assert len(calls) == 1 and result["cycles"] == 1
    assert result["status"] == "failed" and result["model_executed"] is None


def test_invalid_schedule_is_rejected_before_creating_output(tmp_path):
    with pytest.raises(ValueError, match="schedule"):
        asyncio.run(
            measure("http://local", tmp_path / "invalid", duration_s=1, interval_s=1, scripted=True, schedule="unknown")
        )
    assert not (tmp_path / "invalid").exists()


def test_real_profile_observes_existing_run_without_restarting_or_approving():
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path))
        assert request.method == "GET"
        if request.url.path.endswith("/events"):
            return httpx.Response(200, text="id: 1\ndata: {}\n\n")
        return httpx.Response(
            200,
            json={
                "run": {
                    "execution": "real_sdk",
                    "status": "awaiting_human",
                    "model_executed": True,
                    "tokens_in": 12,
                    "tokens_out": 3,
                    "usage_status": "observed",
                }
            },
        )

    async def exercise():
        async with httpx.AsyncClient(base_url="http://local", transport=httpx.MockTransport(handler)) as client:
            for _ in range(2):
                value = await cycle(client, {}, scripted=False, existing_run="already-started")
                assert value["status"] == "awaiting_human" and value["tokens_out"] == 3

    asyncio.run(exercise())
    assert len(calls) == 4


def test_observation_without_real_officer_is_not_end_to_end_pass(tmp_path, monkeypatch):
    import deploy.web_stability as driver

    def handler(request):
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"runtime": "real_sdk", "models_configured": True})
        return httpx.Response(200, json={"csrf_token": "synthetic-observation-csrf"})

    original = httpx.AsyncClient
    monkeypatch.setattr(
        driver.httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(handler))
    )

    async def observe(*args, **kwargs):
        return {"run_id": "synthetic-observation", "status": "awaiting_human"}

    monkeypatch.setattr(driver, "cycle", observe)
    result = asyncio.run(
        measure(
            "http://local",
            tmp_path / "output",
            duration_s=0.01,
            interval_s=0.01,
            scripted=False,
            password="synthetic-observation",
        )
    )
    assert result["status"] == "observation_only"
    assert result["model_executed"] is None
    assert result["schedule"] == "parallel"


def test_real_api_timeout_cancels_and_resets_only_owned_scripted_runs(tmp_path, monkeypatch):
    import deploy.web_stability as driver
    from loanreview.web.app import create_app

    from .test_core import configuration

    assert driver.SCRIPTED_TIMEOUT_SECONDS == 90
    monkeypatch.setattr(driver, "SCRIPTED_TIMEOUT_SECONDS", 0.03)

    async def waiting(context):
        await asyncio.Event().wait()

    app = create_app(configuration(tmp_path), runtime=None, executor=waiting)
    original = httpx.AsyncClient
    monkeypatch.setattr(
        driver.httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.ASGITransport(app=app))
    )

    async def exercise():
        async with app.router.lifespan_context(app):
            report = await measure(
                "http://local",
                tmp_path / "timeout-proof",
                duration_s=2,
                interval_s=3,
                scripted=True,
                password="synthetic-access",
            )
            assert report["status"] == "failed" and len(report["failures"]) == 3
            assert all("full review/decision/export/reset cycle" in item["message"] for item in report["failures"])
            assert all(item["run_id"] for item in report["failures"])
            assert all(item["cleanup"]["ok"] for item in report["failures"])
            assert all(item["cleanup"]["execution_stopped"] for item in report["failures"])
            assert not app.state.manager.runs
            assert not app.state.manager.waiting

    asyncio.run(exercise())


def test_real_profile_failure_never_cancels_or_resets_paid_run():
    import deploy.web_stability as driver

    assert driver.CycleFailure
    calls = []

    def handler(request):
        calls.append(request.method)
        if request.url.path.endswith("/events"):
            return httpx.Response(200, text="")
        return httpx.Response(200, json={"run": {"execution": "real_sdk", "status": "failed"}})

    async def exercise():
        import pytest

        async with httpx.AsyncClient(base_url="http://local", transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(driver.CycleFailure) as failure:
                await cycle(client, {}, scripted=False, existing_run="paid-run")
            assert failure.value.run_id == "paid-run"
            assert failure.value.cleanup["attempted"] is False
            assert failure.value.cleanup["reason"] == "real_profile_observation_only"

    asyncio.run(exercise())
    assert calls == ["GET", "GET"]


def test_cleanup_failure_is_preserved_and_not_reported_as_success():
    from deploy.web_stability import cleanup_scripted_run

    def handler(request):
        if request.url.path.endswith("/reset"):
            return httpx.Response(409, json={"detail": {"code": "RESET_REFUSED"}})
        return httpx.Response(200, json={"run": {"execution_active": False}})

    async def exercise():
        async with httpx.AsyncClient(base_url="http://local", transport=httpx.MockTransport(handler)) as client:
            result = await cleanup_scripted_run(client, {}, "owned-run")
            assert result["ok"] is False and result["execution_stopped"] is True
            assert result["errors"][0]["stage"] == "reset"
            assert "RESET_REFUSED" in result["errors"][0]["message"]

    asyncio.run(exercise())
