"""The browser acceptance profile must execute real tools, not intercepted HTTP responses."""

import time

from fastapi.testclient import TestClient

from .test_core import login, request_run, wait_for


def test_scripted_backend_records_actual_field_rejection_and_requires_http_human(tmp_path):
    from deploy.scripted_web import acceptance_app

    app = acceptance_app(tmp_path, password="synthetic-access")
    with TestClient(app) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        for _ in range(500):
            state = client.get(f"/api/v2/runs/{rid}").json()
            if state["run"]["status"] == "awaiting_human":
                break
            time.sleep(0.02)
        assert state["run"]["execution"] == "test_injected"
        assert state["run"]["model_executed"] is False
        assert state["case"]["case"]["pending_count"] > 0
        findings = client.get(f"/api/v2/runs/{rid}/findings").json()["items"]
        assert len({item["check_id"] for item in findings}) == 20
        escalated = next(item for item in findings if item["check_id"] == "C-USE-002")
        assert escalated["status"] == "needs_human"
        events = app.state.manager.runs[rid].events
        assert any(event["data"].get("rejected_count", 0) > 0 for event in events)
        assert client.get(f"/api/v2/runs/{rid}/report").json()["status"] == "draft"
        assert client.post(f"/api/v2/runs/{rid}/cancel", headers=csrf).status_code == 200
        assert wait_for(client, rid, {"cancelled"})["run"]["execution_active"] is False


def test_draft_editor_validates_length_and_rejects_stale_revision(tmp_path):
    from deploy.scripted_web import acceptance_app

    with TestClient(acceptance_app(tmp_path, password="synthetic-access")) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        for _ in range(500):
            value = client.get(f"/api/v2/runs/{rid}/report").json()
            if value["available"]:
                break
            time.sleep(0.02)
        base = f"/api/v2/runs/{rid}/report"
        assert value["revision"]
        assert client.post(base, headers=csrf, json={"summary": "x" * 601}).status_code == 422
        saved = client.post(
            base, headers=csrf, json={"summary": "人工编辑的合成审核摘要", "expected_revision": value["revision"]}
        )
        assert saved.status_code == 200 and saved.json()["report"]["summary"] == "人工编辑的合成审核摘要"
        stale = client.post(
            base, headers=csrf, json={"summary": "陈旧窗口覆盖", "expected_revision": value["revision"]}
        )
        assert stale.status_code == 409


def test_report_generation_does_not_block_other_sessions(tmp_path, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from deploy.scripted_web import acceptance_app
    from loanreview.mcp_server.agent_service import AgentReviewService

    with TestClient(acceptance_app(tmp_path, password="synthetic-access")) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        for _ in range(500):
            if client.get(f"/api/v2/runs/{rid}/report").json()["available"]:
                break
            time.sleep(0.02)
        entered, release = threading.Event(), threading.Event()
        original = AgentReviewService.dispatch

        def delayed(self, tool, *args, **kwargs):
            if tool == "report_draft":
                entered.set()
                release.wait(2)
            return original(self, tool, *args, **kwargs)

        monkeypatch.setattr(AgentReviewService, "dispatch", delayed)
        with ThreadPoolExecutor(2) as pool:
            draft = pool.submit(
                client.post, f"/api/v2/runs/{rid}/report", headers=csrf, json={"summary": "异步草稿验证"}
            )
            assert entered.wait(2)
            try:
                health = pool.submit(client.get, "/api/v2/health")
                assert health.result(timeout=0.5).status_code == 200
            finally:
                release.set()
            assert draft.result(timeout=3).status_code == 200
