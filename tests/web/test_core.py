"""WS3 first: isolated HTTP/session/queue tests; executor is explicitly injected."""

import asyncio
import io
import json
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from loanreview.harness.run_case import RunResult
from loanreview.web.app import create_app
from loanreview.web.config import WebSettings

ROOT = Path(__file__).resolve().parents[2]


def configuration(tmp_path, **kwargs):
    return WebSettings(
        _env_file=None,
        home=tmp_path / "web",
        access_password="synthetic-access",
        samples_dir=ROOT / "data/v2",
        test_mode=True,
        **kwargs,
    )


def login(client):
    response = client.post("/api/v2/session", json={"password": "synthetic-access"})
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def request_run(client, headers):
    return client.post(
        "/api/v2/runs", json={"sample_id": "dev-001", "review_date": "2026-09-10", "mode": "team"}, headers=headers
    )


def wait_for(client, run_id, states):
    for _ in range(100):
        response = client.get(f"/api/v2/runs/{run_id}")
        if response.json()["run"]["status"] in states:
            return response.json()
        time.sleep(0.03)
    pytest.fail("bounded fake executor did not reach expected state")


async def immediate(context):
    return RunResult("awaiting_human", case_id=context.case_id, message="Injected test executor; no model")


def test_session_csrf_scope_and_fake_label(tmp_path):
    app = create_app(configuration(tmp_path), executor=immediate)
    with TestClient(app) as first:
        assert first.get("/api/v2/runs").status_code == 401
        assert first.post("/api/v2/session", json={"password": "wrong"}).status_code == 401
        csrf = login(first)
        assert request_run(first, {}).status_code == 403
        response = request_run(first, csrf)
        assert response.status_code == 202
        run_id = response.json()["id"]
        detail = wait_for(first, run_id, {"awaiting_human"})
        assert detail["run"]["execution"] == "test_injected" and not detail["run"]["model_executed"]
        assert detail["run"]["case_id"]
        assert first.get(f"/api/v2/runs/{run_id}/documents").json()["count"] > 0
        with TestClient(app, raise_server_exceptions=True) as second:
            login(second)
            assert second.get(f"/api/v2/runs/{run_id}").status_code == 404
            assert second.get(f"/api/v2/runs/{run_id}/events?after=0&once=true").status_code == 404
        assert first.post(f"/api/v2/runs/{run_id}/retry", headers=csrf).status_code == 202


def test_unconfigured_real_runtime_never_queues_or_spawns(tmp_path):
    app = create_app(configuration(tmp_path).model_copy(update={"test_mode": False}), runtime=None)
    with TestClient(app) as client:
        csrf = login(client)
        result = request_run(client, csrf)
        assert result.status_code == 503 and result.json()["detail"]["code"] == "MODEL_NOT_CONFIGURED"
        assert client.get("/api/v2/samples").json()["count"] == 26
        assert client.get("/api/v2/runs").json()["count"] == 0


def test_fake_executor_requires_explicit_test_mode(tmp_path):
    with pytest.raises(ValueError):
        create_app(configuration(tmp_path).model_copy(update={"test_mode": False}), executor=immediate)


def test_queue_at_most_two_and_cancel(tmp_path):
    active = maximum = 0

    async def blocked(context):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        try:
            await asyncio.Event().wait()
        finally:
            active -= 1

    app = create_app(configuration(tmp_path), executor=blocked)
    with TestClient(app) as client:
        csrf = login(client)
        ids = [request_run(client, csrf).json()["id"] for _ in range(3)]
        wait_for(client, ids[0], {"running"})
        wait_for(client, ids[1], {"running"})
        for _ in range(100):
            if maximum == 2:
                break
            time.sleep(0.03)
        last = client.get(f"/api/v2/runs/{ids[2]}").json()["run"]
        assert last["status"] == "queued" and last["queue_position"] == 1 and maximum == 2
        assert client.post(f"/api/v2/runs/{ids[0]}/cancel", headers=csrf).status_code == 200
        wait_for(client, ids[2], {"running"})
        assert maximum == 2


def test_sse_reconnect_cursor_and_origin_guard(tmp_path):
    app = create_app(configuration(tmp_path), executor=immediate)
    with TestClient(app) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        stream = client.get(f"/api/v2/runs/{rid}/events?once=true").text
        ids = [int(line[4:]) for line in stream.splitlines() if line.startswith("id: ")]
        assert ids == sorted(set(ids)) and len(ids) >= 2
        resumed = client.get(f"/api/v2/runs/{rid}/events?once=true", headers={"Last-Event-ID": str(ids[0])}).text
        assert f"id: {ids[0]}\n" not in resumed.replace("\r\n", "\n")
        response = client.post(f"/api/v2/runs/{rid}/retry", headers={**csrf, "Origin": "https://evil.invalid"})
        assert response.status_code == 403


def pdf(encrypted=False, pages=1):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(300, 300)
    if encrypted:
        writer.encrypt("synthetic-password")
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


@pytest.mark.parametrize(
    "name,content",
    [
        ("empty.zip", b""),
        ("secret.pdf", pdf(True)),
        ("too-many.pdf", pdf(pages=101)),
        ("fake.pdf", b"not pdf"),
        ("notes.exe", b"irrelevant"),
    ],
)
def test_upload_rejects_bad_materials(tmp_path, name, content):
    with TestClient(create_app(configuration(tmp_path), executor=immediate)) as client:
        csrf = login(client)
        response = client.post(
            "/api/v2/uploads", headers=csrf, data={"review_date": "2026-09-10"}, files={"file": (name, content)}
        )
        assert response.status_code == 422 and response.json()["detail"]["message"]
        assert not list((tmp_path / "web").rglob("upload.json"))


@pytest.mark.parametrize("entry", ["../escape.pdf", "docs/unrelated.txt", "docs/answer.json"])
def test_zip_rejects_traversal_and_non_material(tmp_path, entry):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(entry, pdf())
    with TestClient(create_app(configuration(tmp_path), executor=immediate)) as client:
        csrf = login(client)
        response = client.post(
            "/api/v2/uploads",
            headers=csrf,
            data={"review_date": "2026-09-10"},
            files={"file": ("upload.zip", archive.getvalue())},
        )
        assert response.status_code == 422


def test_upload_valid_pdf_and_session_scope(tmp_path):
    with TestClient(create_app(configuration(tmp_path), executor=immediate)) as client:
        csrf = login(client)
        response = client.post(
            "/api/v2/uploads", headers=csrf, data={"review_date": "2026-09-10"}, files={"file": ("document.pdf", pdf())}
        )
        assert response.status_code == 201 and response.json()["pages"] == 1
        uid = response.json()["upload_id"]
        client.delete("/api/v2/session", headers=csrf)
        csrf = login(client)
        response = client.post(
            "/api/v2/runs", headers=csrf, json={"upload_id": uid, "review_date": "2026-09-10", "mode": "team"}
        )
        assert response.status_code == 404


def test_reset_or_new_session_does_not_reset_daily_limit(tmp_path):
    with TestClient(create_app(configuration(tmp_path, daily_runs=1), executor=immediate)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        assert client.post(f"/api/v2/runs/{rid}/reset", headers=csrf).status_code == 200
        assert request_run(client, csrf).status_code == 429
        client.delete("/api/v2/session", headers=csrf)
        csrf = login(client)
        assert request_run(client, csrf).status_code == 429


def test_restart_preserves_session_events_and_quota(tmp_path):
    config = configuration(tmp_path, daily_runs=1)
    with TestClient(create_app(config, executor=immediate)) as client:
        csrf = login(client)
        cookie = client.cookies.get("lr_session")
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        for _ in range(50):
            if client.get(f"/api/v2/runs/{rid}").json()["run"].get("finished_at"):
                break
            time.sleep(0.02)
    with TestClient(create_app(config, executor=immediate)) as client:
        client.cookies.set("lr_session", cookie, path="/api/v2")
        detail = client.get(f"/api/v2/runs/{rid}")
        assert detail.status_code == 200 and detail.json()["run"]["status"] == "awaiting_human"
        assert "run_finished" in client.get(f"/api/v2/runs/{rid}/events?once=true").text
        assert request_run(client, csrf).status_code == 429


def test_failed_executor_preserves_recorded_usage_and_real_case_state(tmp_path):
    async def failed(context):
        from loanreview.store.agent_store import begin_agent_run

        run = begin_agent_run(context.repo, context.case_id)
        context.repo.record_swarm_usage(run.run_id, 11, 7)
        raise RuntimeError("synthetic-access must not be leaked")

    with TestClient(create_app(configuration(tmp_path), executor=failed)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        result = wait_for(client, rid, {"failed"})
        assert (result["run"]["tokens_in"], result["run"]["tokens_out"]) == (11, 7)
        assert result["run"]["model_executed"] and result["run"]["execution"] == "test_injected"
        assert result["case"] and "synthetic-access" not in json.dumps(result)


def test_replay_is_readonly_complete_owned_and_persistent(tmp_path):
    calls = []

    async def recorded(context):
        calls.append(context.case_id)
        return await immediate(context)

    config = configuration(tmp_path)
    with TestClient(create_app(config, executor=recorded)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        for _ in range(100):
            replay = client.get(f"/api/v2/runs/{rid}/replay")
            if replay.status_code == 200:
                break
            time.sleep(0.03)
        assert replay.status_code == 200 and replay.json()["readonly"] is True
        assert replay.json()["run"]["execution"] == "test_injected" and not replay.json()["run"]["model_executed"]
        assert replay.json()["events"][-1]["kind"] == "run_finished" and replay.json()["recorded_at"]
        cookie = client.cookies.get("lr_session")
        client.cookies.clear()
        login(client)
        assert client.get(f"/api/v2/runs/{rid}/replay").status_code == 404
    with TestClient(create_app(config, executor=recorded)) as client:
        client.cookies.set("lr_session", cookie, path="/api/v2")
        assert client.get(f"/api/v2/runs/{rid}/replay").json()["events"] == replay.json()["events"]
        assert len(calls) == 1


def test_active_run_cannot_be_labelled_replay(tmp_path):
    async def blocked(context):
        await asyncio.Event().wait()

    with TestClient(create_app(configuration(tmp_path), executor=blocked)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"running"})
        assert client.get(f"/api/v2/runs/{rid}/replay").status_code == 409
