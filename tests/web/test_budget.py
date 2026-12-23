"""FIN-T43 measured token counters in isolated, clearly labelled injected runs."""

from fastapi.testclient import TestClient
from sqlmodel import Session

from loanreview.harness.run_case import RunResult
from loanreview.store.agent_store import begin_agent_run
from loanreview.store.models import RunRow
from loanreview.web.app import create_app

from .test_core import configuration, login, request_run, wait_for


def test_daily_token_alert_survives_reset_logout_restart_without_double_counting(tmp_path):
    async def measured_fixture(context):
        run = begin_agent_run(context.repo, context.case_id)
        with Session(context.repo.engine) as session:
            row = session.get(RunRow, run.run_id)
            row.tokens_in, row.tokens_out = 7, 5
            session.add(row)
            session.commit()
        return RunResult("failed", context.case_id, run.run_id, "injected protocol usage")

    config = configuration(tmp_path, daily_token_budget=10)
    app = create_app(config, runtime=None, executor=measured_fixture)
    with TestClient(app) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"failed"})
        for _ in range(3):
            client.get(f"/api/v2/runs/{rid}")
        budget = client.get("/api/v2/budget").json()
        assert budget["used_tokens"] == 12 and budget["status"] == "warning"
        assert budget["budget_tokens"] == 10 and budget["usage_origin"] == "test_injected"
        events = app.state.manager.runs[rid].events
        assert sum(item["kind"] == "daily_budget_warning" for item in events) == 1
        assert client.post(f"/api/v2/runs/{rid}/reset", headers=csrf).status_code == 200
        assert client.delete("/api/v2/session", headers=csrf).status_code == 200
        login(client)
        assert client.get("/api/v2/budget").json()["used_tokens"] == 12
    with TestClient(create_app(config, runtime=None, executor=measured_fixture)) as client:
        login(client)
        budget = client.get("/api/v2/budget").json()
        assert budget["used_tokens"] == 12 and budget["status"] == "warning"


def test_unconfigured_daily_budget_is_not_reported_as_passing(tmp_path):
    with TestClient(create_app(configuration(tmp_path), runtime=None)) as client:
        assert client.get("/api/v2/budget").status_code == 401
        login(client)
        budget = client.get("/api/v2/budget").json()
        assert budget["status"] == "not_configured" and budget["budget_tokens"] is None


def test_restart_recovers_committed_usage_after_host_summary_was_not_saved(tmp_path):
    from loanreview.store.agent_store import open_agent_case
    from loanreview.web.contracts import StartRun
    from loanreview.web.manager import Manager
    from loanreview.web.materials import copy_materials

    config = configuration(tmp_path, daily_token_budget=10)
    manager = Manager(config, None, executor=lambda context: None)
    session, cookie = manager.login("synthetic-access")
    request = StartRun(sample_id="dev-001", review_date="2026-09-10")
    record = manager.enqueue(session["id"], request)
    copy_materials(manager.source(session["id"], request), record.home / "materials", request.review_date)
    repo = manager.repository(record)
    cid = open_agent_case(repo, record.home / "materials", request.review_date)
    record.summary.update(case_id=cid, status="running")
    manager.save(record)  # Last host checkpoint before a simulated abrupt process stop.
    sdk_run = begin_agent_run(repo, cid)
    with Session(repo.engine) as db:
        row = db.get(RunRow, sdk_run.run_id)
        row.tokens_in, row.tokens_out = 17, 3
        db.add(row)
        db.commit()
    repo.engine.dispose()
    with TestClient(create_app(config, runtime=None)) as client:
        client.cookies.set("lr_session", cookie, path="/api/v2")
        recovered = client.get(f"/api/v2/runs/{record.summary['id']}").json()["run"]
        assert recovered["status"] == "failed" and recovered["tokens_in"] == 17 and recovered["tokens_out"] == 3
        assert client.get("/api/v2/budget").json()["used_tokens"] == 20


def test_observed_model_execution_does_not_regress_when_usage_is_missing(tmp_path):
    async def missing_usage(context):
        run = begin_agent_run(context.repo, context.case_id)
        return RunResult("failed", context.case_id, run.run_id, "injected missing usage", model_executed=True)

    with TestClient(create_app(configuration(tmp_path), runtime=None, executor=missing_usage)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        result = wait_for(client, rid, {"failed"})["run"]
        assert result["model_executed"] is True
        assert result["usage_status"] == "unknown"
        assert result["execution"] == "test_injected"
        assert client.get("/api/v2/budget").json()["unmeasured_runs"] == 1
