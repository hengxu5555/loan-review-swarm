"""Explicit injected Flow segments over synthetic pages; no model or MCP process."""

import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas
from sqlmodel import Session, select

from loanreview.fields.store import FieldValueRow
from loanreview.harness.run_case import RunResult
from loanreview.harness.settings import ModelAlias, Settings
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.agent_service import AgentReviewService
from loanreview.store.agent_models import AgentGrantRow, ToolConfirmationRow
from loanreview.store.agent_store import begin_agent_run, finish_agent_run, issue_agent_tokens
from loanreview.store.models import CaseRow, DecisionRow, RunRow
from loanreview.web.app import create_app
from loanreview.web.config import WebSettings


def wait_finished(client, rid):
    for _ in range(200):
        response = client.get(f"/api/v2/runs/{rid}")
        data = response.json()
        if data["run"].get("finished_at") and not data["run"]["execution_active"]:
            return data
        time.sleep(0.01)
    pytest.fail("explicit injected segment did not stop")


@pytest.fixture
def setup(tmp_path):
    source = tmp_path / "samples/dev/dev-001"
    (source / "docs").mkdir(parents=True)
    canvas = Canvas(str(source / "docs/material.pdf"))
    canvas.drawString(40, 780, "Synthetic invoice fixture")
    canvas.save()
    (source / "case.json").write_text(json.dumps({"review_date": "2026-12-22"}))
    alias = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="test", model="offline")
    runtime = Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias,
                       LR_FLOW_SEGMENT_DOCUMENTS=True)
    config = WebSettings(_env_file=None, home=tmp_path / "web", samples_dir=tmp_path / "samples",
                         access_password="synthetic-access", test_mode=True)
    calls = []

    async def segment(context):
        run = begin_agent_run(context.repo, context.case_id)
        tokens = issue_agent_tokens(context.repo, run.run_id)
        with Session(context.repo.engine) as session:
            before = session.exec(select(FieldValueRow)).all()
        calls.append({"sdk_id": run.run_id, "case_id": context.case_id, "case_dir": context.case_dir,
                      "before_fields": len(before), "tokens": set(tokens.values())})
        if not before:
            service = AgentReviewService(context.repo)
            principal = AgentPrincipal("doc_clerk", context.case_id, run.run_id)
            result = service.dispatch("doc_classify", {
                "case_id": context.case_id, "actor": principal.actor, "doc": "D01", "doc_type": "invoice",
                "version": "na", "evidence": ["D01:L1.1"],
            }, principal=principal)
            assert result["ok"], result
            result = service.dispatch("fields_submit", {
                "case_id": context.case_id, "actor": principal.actor, "doc": "D01",
                "fields": [{"key": "total_with_tax", "value": None, "note": "Synthetic page omits amount"}],
            }, principal=principal)
            assert result["ok"], result
        folder = context.record.home / "output" / run.run_id
        folder.mkdir(parents=True)
        (folder / "trajectory.jsonl").write_text(json.dumps({
            "kind": "synthetic_segment", "data": {"task_id": run.run_id, "synthetic_seed": True},
        }) + "\n")
        number = len(calls)
        finish_agent_run(context.repo, run.run_id, error="Explicit synthetic segment stop",
                         input_tokens=number * 10, output_tokens=number * 2)
        return RunResult("failed", context.case_id, run.run_id, "Explicit injected segment, no model",
                         number * 10, number * 2, scope="flow")

    app = create_app(config, runtime=runtime, executor=segment)
    return app, source, calls, config, runtime, segment


def login(client):
    response = client.post("/api/v2/session", json={"password": "synthetic-access"})
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def start(client, csrf):
    response = client.post("/api/v2/runs", headers=csrf, json={
        "sample_id": "dev-001", "review_date": "2026-12-22", "mode": "flow",
    })
    assert response.status_code == 202, response.text
    rid = response.json()["id"]
    wait_finished(client, rid)
    return rid


def test_resume_preserves_case_fields_events_and_accumulates_every_sdk_attempt(setup, monkeypatch):
    app, _, calls, _, _, _ = setup
    with TestClient(app) as client:
        csrf = login(client)
        rid = start(client, csrf)
        manager = app.state.manager
        run = manager.runs[rid]
        assert client.get(f"/api/v2/runs/{rid}").json()["run"]["resume_available"] is True

        def no_recopy(*args):
            raise AssertionError("Resume must retain the original isolated material directory")

        monkeypatch.setattr("loanreview.web.manager.copy_materials", no_recopy)
        response = client.post(f"/api/v2/runs/{rid}/resume", headers=csrf)
        assert response.status_code == 202, response.text
        assert response.json()["id"] == rid and response.json()["attempt"] == 2
        after = wait_finished(client, rid)["run"]
        assert (after["tokens_in"], after["tokens_out"]) == (30, 6)
        assert len(calls) == 2 and calls[1]["before_fields"] == 1
        assert calls[0]["case_id"] == calls[1]["case_id"]
        assert calls[0]["case_dir"] == calls[1]["case_dir"]
        assert calls[0]["sdk_id"] != calls[1]["sdk_id"]
        assert calls[0]["tokens"].isdisjoint(calls[1]["tokens"])
        for _ in range(3):
            assert client.get(f"/api/v2/runs/{rid}").json()["run"]["tokens_in"] == 30
        assert client.get("/api/v2/budget").json()["used_tokens"] == 36
        events = [event for event in run.events if event["kind"] == "synthetic_segment"]
        assert len(events) == 2 and len({event["data"]["task_id"] for event in events}) == 2
        assert any(event["kind"] == "resume_requested" for event in run.events)
        assert list(manager.daily.values()) == [2]
        with Session(run.repo.engine) as session:
            assert len(session.exec(select(RunRow)).all()) == 2
            assert all(grant.revoked for grant in session.exec(select(AgentGrantRow)).all())
        manager.recover_usage(run)
        assert run.summary["tokens_in"] == 30


@pytest.mark.parametrize("change", [
    "disabled", "team", "evolution", "active", "origin", "draft", "decision", "confirmation", "grant", "source", "copy",
])
def test_resume_rejects_outside_explicit_unapproved_unchanged_dev_flow(setup, change):
    app, source, calls, _, runtime, _ = setup
    with TestClient(app) as client:
        csrf = login(client)
        rid = start(client, csrf)
        run = app.state.manager.runs[rid]
        if change == "disabled":
            runtime.flow_segment_documents = False
        elif change == "team":
            run.summary["mode"] = "team"
        elif change == "evolution":
            run.request["sample_id"] = "evolution-001"
        elif change == "active":
            run.summary["status"] = "running"
        elif change == "origin":
            run.summary["execution"] = "real_sdk"
        elif change in {"draft", "decision", "confirmation", "grant"}:
            with Session(run.repo.engine) as session:
                if change == "draft":
                    case = session.get(CaseRow, run.summary["case_id"])
                    case.report_json = "{}"
                    session.add(case)
                elif change == "decision":
                    session.add(DecisionRow(decision_id="synthetic-decision", case_id=run.summary["case_id"],
                                            finding_id="synthetic-finding", payload="{}"))
                elif change == "confirmation":
                    session.add(ToolConfirmationRow(token_hash="synthetic-confirmation", case_id=run.summary["case_id"],
                        run_id=run.summary["sdk_run_id"], actor="chief_reviewer", tool="report_finalize",
                        args_sha="synthetic-digest", interaction_id="synthetic-interaction",
                        reviewer="Synthetic test officer", expires_at=0, consumed=True))
                else:
                    grant = session.exec(select(AgentGrantRow)).first()
                    grant.revoked = False
                    session.add(grant)
                session.commit()
        else:
            path = source if change == "source" else run.home / "materials"
            with (path / "docs/material.pdf").open("ab") as stream:
                stream.write(b"\n% synthetic mutation\n")
        response = client.post(f"/api/v2/runs/{rid}/resume", headers=csrf)
        assert response.status_code == 409, response.text
        assert len(calls) == 1


def test_resume_is_owner_csrf_and_daily_quota_scoped_and_retry_still_new_run(setup):
    app, _, calls, _, _, _ = setup
    with TestClient(app) as owner:
        csrf = login(owner)
        rid = start(owner, csrf)
        assert owner.post(f"/api/v2/runs/{rid}/resume").status_code == 403
        with TestClient(app) as other:
            other_csrf = login(other)
            assert other.post(f"/api/v2/runs/{rid}/resume", headers=other_csrf).status_code == 404
        app.state.manager.config.daily_runs = 1
        assert owner.post(f"/api/v2/runs/{rid}/resume", headers=csrf).status_code == 429
        assert len(calls) == 1
        app.state.manager.config.daily_runs = 50
        retried = owner.post(f"/api/v2/runs/{rid}/retry", headers=csrf)
        assert retried.status_code == 202 and retried.json()["id"] != rid


def test_simultaneous_resume_cannot_enqueue_same_attempt_twice(setup):
    app, _, _, _, _, _ = setup
    with TestClient(app) as client:
        csrf = login(client)
        rid = start(client, csrf)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: client.post(f"/api/v2/runs/{rid}/resume", headers=csrf), range(2)))
        assert sorted(response.status_code for response in responses) == [202, 409]
        wait_finished(client, rid)
        assert app.state.manager.runs[rid].summary["attempt"] == 2


def test_restart_recovers_all_attempts_without_rebilling_or_replaying_old_trajectory(setup):
    app, _, calls, config, runtime, segment = setup
    with TestClient(app) as client:
        csrf = login(client)
        rid = start(client, csrf)
        assert client.post(f"/api/v2/runs/{rid}/resume", headers=csrf).status_code == 202
        wait_finished(client, rid)
        cookies = dict(client.cookies)
    restarted = create_app(config, runtime=runtime, executor=segment)
    with TestClient(restarted) as client:
        client.cookies.update(cookies)
        before = client.get(f"/api/v2/runs/{rid}").json()["run"]
        assert (before["tokens_in"], before["tokens_out"]) == (30, 6)
        assert before["resume_available"] is True
        assert client.get("/api/v2/budget").json()["used_tokens"] == 36
        assert client.post(f"/api/v2/runs/{rid}/resume", headers=csrf).status_code == 202
        after = wait_finished(client, rid)["run"]
        assert (after["tokens_in"], after["tokens_out"]) == (60, 12)
        assert client.get("/api/v2/budget").json()["used_tokens"] == 72
        record = restarted.state.manager.runs[rid]
        assert len([event for event in record.events if event["kind"] == "synthetic_segment"]) == 3
        assert len(calls) == 3 and calls[2]["before_fields"] == 1


def test_queued_resume_rechecks_materials_before_executing_any_new_segment(setup, monkeypatch):
    from loanreview.web import resume as resume_module

    app, source, calls, _, _, _ = setup
    with TestClient(app) as client:
        csrf = login(client)
        rid = start(client, csrf)
        original = resume_module.validate_resume

        def change_after_admission(manager, run):
            fingerprint = original(manager, run)
            with (source / "docs/material.pdf").open("ab") as stream:
                stream.write(b"\n% changed after explicit request\n")
            return fingerprint

        monkeypatch.setattr(resume_module, "validate_resume", change_after_admission)
        assert client.post(f"/api/v2/runs/{rid}/resume", headers=csrf).status_code == 202
        result = wait_finished(client, rid)["run"]
        assert result["status"] == "failed" and result["attempt"] == 2
        assert len(calls) == 1 and result["tokens_in"] == 10
