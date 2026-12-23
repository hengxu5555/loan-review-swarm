"""Adversarial requests use isolated state and explicit injected executors only."""

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from loanreview.web.app import create_app

from .test_core import configuration, immediate, login, pdf, request_run, wait_for


async def test_chunked_upload_stops_before_multipart_spools_unbounded_body(tmp_path):
    app = create_app(configuration(tmp_path, upload_bytes=1024), runtime=None, executor=immediate)
    consumed = 0

    async def chunks():
        nonlocal consumed
        yield b'--bounded\r\nContent-Disposition: form-data; name="file"; filename="large.pdf"\r\n\r\n'
        for _ in range(20):
            consumed += 1
            yield b"x" * 32768
        yield b'\r\n--bounded\r\nContent-Disposition: form-data; name="review_date"\r\n\r\n2026-09-10'
        yield b"\r\n--bounded--\r\n"

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://testserver") as client:
        session = await client.post("/api/v2/session", json={"password": "synthetic-access"})
        result = await client.post(
            "/api/v2/uploads",
            headers={
                "X-CSRF-Token": session.json()["csrf_token"],
                "Content-Type": "multipart/form-data; boundary=bounded",
            },
            content=chunks(),
        )
    assert result.status_code == 413
    assert consumed < 5, "body limit must stop receiving before multipart spools the entire file"
    assert not list((tmp_path / "web").rglob("upload.json"))


@pytest.mark.parametrize("origin", ["http://testserver", "https://testserver/extra", "null", "https://u@testserver"])
def test_https_login_rejects_different_scheme_or_non_origin_value(tmp_path, origin):
    app = create_app(configuration(tmp_path), runtime=None)
    with TestClient(app, base_url="https://testserver") as client:
        result = client.post("/api/v2/session", json={"password": "synthetic-access"}, headers={"Origin": origin})
        assert result.status_code == 403
        assert not client.cookies.get("lr_session")


def test_login_rejects_browser_cross_site_request_even_without_origin(tmp_path):
    with TestClient(create_app(configuration(tmp_path), runtime=None)) as client:
        response = client.post(
            "/api/v2/session",
            json={"password": "synthetic-access"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert response.status_code == 403 and not client.cookies.get("lr_session")


def test_request_exception_never_returns_known_secret(tmp_path, monkeypatch):
    from loanreview.web import app as web_app

    secret = "synthetic-access"

    def bad(*args):
        raise ValueError(f"parser rejected {secret}")

    monkeypatch.setattr(web_app, "unpack", bad)
    with TestClient(create_app(configuration(tmp_path), runtime=None)) as client:
        csrf = login(client)
        result = client.post(
            "/api/v2/uploads", headers=csrf, data={"review_date": "2026-09-10"}, files={"file": ("file.pdf", pdf())}
        )
        assert result.status_code == 422 and secret not in result.text


def test_reset_waits_for_running_evidence_thread(tmp_path, monkeypatch):
    from loanreview.web import readers

    entered, release = threading.Event(), threading.Event()

    def slow_read(manager, run):
        entered.set()
        assert release.wait(5)
        # A real page render/cache writer may finish after the request is cancelled.
        (run.home / "late-cache").mkdir(exist_ok=True)
        return {"items": [], "count": 0}

    app = create_app(configuration(tmp_path), runtime=None, executor=immediate)
    with TestClient(app) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        folder = app.state.manager.runs[rid].home
        monkeypatch.setattr(readers, "documents", slow_read)
        with ThreadPoolExecutor(max_workers=2) as pool:
            reading = pool.submit(client.get, f"/api/v2/runs/{rid}/documents")
            assert entered.wait(3)
            reset = pool.submit(client.post, f"/api/v2/runs/{rid}/reset", headers=csrf)
            try:
                with pytest.raises(TimeoutError):
                    reset.result(timeout=0.1)
            finally:
                release.set()
            assert reading.result().status_code == 200
            assert reset.result().status_code == 200
        assert not folder.exists()
        assert client.get(f"/api/v2/runs/{rid}").status_code == 404


def test_error_result_and_event_titles_redact_known_secret(tmp_path):
    from loanreview.harness.run_case import RunResult

    async def failure(context):
        context.manager.emit(context.record, "failure", "bad synthetic-access", {"reason": "synthetic-access"})
        return RunResult("failed", context.case_id, message="request failed synthetic-access")

    app = create_app(configuration(tmp_path), runtime=None, executor=failure)
    with TestClient(app) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        result = wait_for(client, rid, {"failed"})
        assert "synthetic-access" not in json.dumps(result)
        assert "synthetic-access" not in client.get(f"/api/v2/runs/{rid}/events?once=true").text
        folder = app.state.manager.runs[rid].home
        assert "synthetic-access" not in (folder / "run.json").read_text()


def test_public_origin_proxy_https_is_explicit_and_forwarded_headers_are_not_authority(tmp_path):
    app = create_app(configuration(tmp_path, public_origin="https://review.example"), runtime=None)
    with TestClient(app, base_url="http://internal:8000") as client:
        assert (
            client.post(
                "/api/v2/session", json={"password": "synthetic-access"}, headers={"Origin": "https://review.example"}
            ).status_code
            == 200
        )
        denied = client.post(
            "/api/v2/session",
            json={"password": "synthetic-access"},
            headers={
                "Origin": "https://attacker.example",
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "attacker.example",
            },
        )
        assert denied.status_code == 403
        assert client.get("/api/v2/health").json()["public_origin_configured"] is True


@pytest.mark.parametrize("value", ["https://example/", "https://u:p@example", "https://example?q=1", "ftp://example"])
def test_public_origin_configuration_rejects_non_origin(tmp_path, value):
    with pytest.raises(ValueError):
        configuration(tmp_path, public_origin=value)


def test_unhandled_request_error_is_generic_and_not_logged(tmp_path, monkeypatch, caplog):
    app = create_app(configuration(tmp_path), runtime=None)

    def failure():
        raise RuntimeError("sensitive synthetic-access")

    monkeypatch.setattr(app.state.manager, "samples", failure)
    with TestClient(app) as client:
        login(client)
        result = client.get("/api/v2/samples")
        assert result.status_code == 500 and result.json()["detail"]["code"] == "REQUEST_FAILED"
        assert "synthetic-access" not in result.text + caplog.text


def test_concurrent_lazy_repository_creation_uses_one_engine(tmp_path, monkeypatch):
    import time

    from loanreview.web import manager as module
    from loanreview.web.contracts import StartRun

    app = create_app(configuration(tmp_path), runtime=None, executor=immediate)
    manager = app.state.manager
    owner, _ = manager.login("synthetic-access")
    run = manager.enqueue(owner["id"], StartRun(sample_id="dev-001", review_date="2026-09-10"))
    original, calls = module.Repository, []
    start = threading.Barrier(2)

    def slow_factory(*args):
        calls.append(1)
        time.sleep(0.05)
        return original(*args)

    def get():
        start.wait(timeout=2)
        return manager.repository(run)

    monkeypatch.setattr(module, "Repository", slow_factory)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(get), pool.submit(get)]
        repositories = [future.result() for future in futures]
    try:
        assert len(calls) == 1 and repositories[0] is repositories[1]
    finally:
        for repo in repositories:
            repo.engine.dispose()


def test_parallel_json_writes_use_independent_temporary_files(tmp_path, monkeypatch):
    from pathlib import Path

    from loanreview.web.manager import write_json

    target = tmp_path / "shared.json"
    barrier = threading.Barrier(2)
    original = Path.replace

    def synchronize(self, destination):
        barrier.wait(timeout=3)
        return original(self, destination)

    monkeypatch.setattr(Path, "replace", synchronize)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write_json, target, {"value": value}) for value in (1, 2)]
        for future in futures:
            future.result()
    assert json.loads(target.read_text())["value"] in {1, 2}
    assert list(tmp_path.iterdir()) == [target]


async def test_request_authenticated_before_logout_cannot_enqueue_after_logout(tmp_path):
    app = create_app(configuration(tmp_path), runtime=None, executor=immediate)
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed():
        entered.set()
        await release.wait()
        yield b'{"sample_id":"dev-001","review_date":"2026-09-10","mode":"team"}'

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://testserver") as client:
        session = (await client.post("/api/v2/session", json={"password": "synthetic-access"})).json()
        csrf = {"X-CSRF-Token": session["csrf_token"]}
        starting = asyncio.create_task(
            client.post("/api/v2/runs", headers={**csrf, "Content-Type": "application/json"}, content=delayed())
        )
        await entered.wait()
        assert (await client.delete("/api/v2/session", headers=csrf)).status_code == 200
        release.set()
        assert (await starting).status_code == 401
        assert not app.state.manager.runs


def test_invalid_upload_form_closes_spooled_file(tmp_path, monkeypatch):
    from starlette.datastructures import UploadFile

    closed = []
    original = UploadFile.close

    async def close(self):
        closed.append(self.filename)
        await original(self)

    monkeypatch.setattr(UploadFile, "close", close)
    with TestClient(create_app(configuration(tmp_path), runtime=None)) as client:
        csrf = login(client)
        response = client.post(
            "/api/v2/uploads", headers=csrf, files={"file": ("fixture.pdf", pdf())}, data={"review_date": "invalid"}
        )
        assert response.status_code == 422 and closed == ["fixture.pdf"]
