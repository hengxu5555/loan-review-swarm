"""Trusted Web officer tests use actual isolated repositories, no model requests."""

import time

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from loanreview.harness.officer import Interaction
from loanreview.harness.run_case import RunResult
from loanreview.schemas import Finding, Producer
from loanreview.store.agent_store import begin_agent_run
from loanreview.store.models import CaseRow, FindingRow
from loanreview.web.app import create_app

from .test_core import configuration, login, request_run, wait_for


def seed_finding(context):
    run = begin_agent_run(context.repo, context.case_id)
    finding = Finding(
        case_id=context.case_id,
        check_id="C-USE-002",
        status="needs_human",
        severity="major",
        title="合成用途待核",
        message="独立测试夹具，非模型发现",
        producer=Producer(kind="semantic", name="fixture"),
    )
    with Session(context.repo.engine) as session:
        session.add(
            FindingRow(
                finding_id=finding.finding_id,
                case_id=finding.case_id,
                check_id=finding.check_id,
                subject_key="case",
                run_id=run.run_id,
                payload=finding.model_dump_json(),
            )
        )
        case = session.get(CaseRow, context.case_id)
        case.status = "awaiting_human"
        session.add(case)
        session.commit()
    return run, finding


def await_confirmation(client, rid):
    for _ in range(100):
        data = client.get(f"/api/v2/runs/{rid}").json()
        if data["confirmations"]:
            return data["confirmations"][0]
        time.sleep(0.03)
    pytest.fail("injected officer did not publish confirmation")


@pytest.mark.parametrize("approved", [True, False])
def test_sdk_confirmation_bound_to_session_args_snapshot_and_single_interrupt(tmp_path, approved):
    observed = []

    async def executor(context):
        run, finding = seed_finding(context)
        args = {
            "case_id": context.case_id,
            "actor": "chief_reviewer",
            "finding_id": finding.finding_id,
            "action": "REQUEST_DOCS",
            "comment": "补充模拟凭证",
            "promote_to_policy": False,
        }
        response = await context.officer.confirm(
            Interaction("interrupt-once", "call-1", "mcp_lr_decision_record", args)
        )
        observed.append(response)
        return RunResult("awaiting_human", context.case_id, run.run_id, "explicit fixture")

    with TestClient(create_app(configuration(tmp_path), executor=executor)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        item = await_confirmation(client, rid)
        endpoint = f"/api/v2/runs/{rid}/confirmations/{item['id']}"
        body = {
            "approved": approved,
            "reviewer": "测试审核员",
            "feedback": "逐项确认",
            "args_sha": item["args_sha"],
            "resource_version": item["resource_version"],
        }
        assert client.post(endpoint, headers=csrf, json={**body, "args_sha": "a" * 64}).status_code == 409
        assert client.post(endpoint, headers=csrf, json={**body, "approved": "true"}).status_code == 422
        assert not observed
        cookie = client.cookies.get("lr_session")
        client.cookies.clear()
        other = login(client)
        assert client.post(endpoint, headers=other, json=body).status_code == 404
        client.cookies.clear()
        client.cookies.set("lr_session", cookie, path="/api/v2")
        assert client.post(endpoint, headers=csrf, json=body).status_code == 200
        wait_for(client, rid, {"awaiting_human"})
        for _ in range(30):
            if observed:
                break
            time.sleep(0.02)
        assert observed[0].approved is approved and observed[0].interaction_id == "interrupt-once"
        assert client.post(endpoint, headers=csrf, json=body).status_code == 409


def test_resource_mutation_rejects_stale_approval_and_resumes_decline(tmp_path):
    contexts, observed = [], []

    async def executor(context):
        contexts.append(context)
        run, finding = seed_finding(context)
        args = {
            "case_id": context.case_id,
            "actor": "chief_reviewer",
            "finding_id": finding.finding_id,
            "action": "REQUEST_DOCS",
            "comment": "补充模拟凭证",
        }
        observed.append(
            await context.officer.confirm(Interaction("change-test", "call", "mcp_lr_decision_record", args))
        )
        return RunResult("awaiting_human", context.case_id, run.run_id)

    with TestClient(create_app(configuration(tmp_path), executor=executor)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        item = await_confirmation(client, rid)
        with Session(contexts[0].repo.engine) as session:
            case = session.get(CaseRow, contexts[0].case_id)
            case.facts_json = case.facts_json.replace('"allow_invoice_deferral":false', '"allow_invoice_deferral":true')
            session.add(case)
            session.commit()
        response = client.post(
            f"/api/v2/runs/{rid}/confirmations/{item['id']}",
            headers=csrf,
            json={
                "approved": True,
                "reviewer": "审核员",
                "args_sha": item["args_sha"],
                "resource_version": item["resource_version"],
            },
        )
        assert response.status_code == 409 and response.json()["detail"]["code"] == "RESOURCE_CHANGED"
        for _ in range(30):
            if observed:
                break
            time.sleep(0.02)
        assert observed and observed[0].approved is False


def test_readonly_evidence_and_incomplete_draft_cannot_finalize(tmp_path):
    async def executor(context):
        run, _ = seed_finding(context)
        return RunResult("awaiting_human", context.case_id, run.run_id)

    with TestClient(create_app(configuration(tmp_path), executor=executor)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        page = client.get(f"/api/v2/runs/{rid}/documents/D01/pages/1")
        assert page.status_code == 200 and page.json()["width"] > 0
        assert page.json()["lines"] or page.json()["warning"]
        assert client.get(page.json()["image_url"]).status_code == 200
        assert client.get(f"/api/v2/runs/{rid}/report").json()["available"] is False
        assert client.post(f"/api/v2/runs/{rid}/report", headers=csrf, json={"summary": ""}).status_code == 409
        result = client.post(
            f"/api/v2/runs/{rid}/actions", headers=csrf, json={"tool": "report_finalize", "arguments": {}}
        )
        assert result.status_code == 200
        item = result.json()
        assert (
            client.post(
                f"/api/v2/runs/{rid}/confirmations/{item['id']}",
                headers=csrf,
                json={
                    "approved": True,
                    "reviewer": "审核员",
                    "args_sha": item["args_sha"],
                    "resource_version": item["resource_version"],
                },
            ).status_code
            == 409
        )


def test_removed_confirmation_target_declines_waiter_instead_of_hanging(tmp_path, monkeypatch):
    from loanreview.web import manager as module

    observed = []

    async def executor(context):
        run, finding = seed_finding(context)
        args = {
            "case_id": context.case_id,
            "actor": "chief_reviewer",
            "finding_id": finding.finding_id,
            "action": "REQUEST_DOCS",
            "comment": "材料补录确认",
        }
        observed.append(await context.officer.confirm(Interaction("gone", "call", "mcp_lr_decision_record", args)))
        return RunResult("awaiting_human", context.case_id, run.run_id)

    with TestClient(create_app(configuration(tmp_path), runtime=None, executor=executor)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        pending = await_confirmation(client, rid)

        def unavailable(*args):
            raise ValueError("原结论已被新版本替代")

        monkeypatch.setattr(module, "snapshot_tool_confirmation", unavailable)
        result = client.post(
            f"/api/v2/runs/{rid}/confirmations/{pending['id']}",
            headers=csrf,
            json={
                "approved": True,
                "reviewer": "审核员",
                "args_sha": pending["args_sha"],
                "resource_version": pending["resource_version"],
            },
        )
        assert result.status_code == 409 and result.json()["detail"]["code"] == "RESOURCE_CHANGED"
        for _ in range(50):
            if observed:
                break
            time.sleep(0.01)
        assert observed and observed[0].approved is False


def test_snapshot_changes_during_nonce_issuance_do_not_execute_action(tmp_path, monkeypatch):
    from sqlmodel import select

    from loanreview.store.models import ToolCallRow
    from loanreview.web import manager as module

    contexts = []

    async def executor(context):
        contexts.append(context)
        run, _ = seed_finding(context)
        return RunResult("awaiting_human", context.case_id, run.run_id)

    with TestClient(create_app(configuration(tmp_path), runtime=None, executor=executor)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        pending = client.post(
            f"/api/v2/runs/{rid}/actions", headers=csrf, json={"tool": "report_finalize", "arguments": {}}
        ).json()
        original = module.issue_tool_confirmation

        def change_before_issuing(repo, *args):
            with Session(repo.engine) as session:
                row = session.get(CaseRow, contexts[0].case_id)
                row.report_json = '{"changed":true}'
                session.add(row)
                session.commit()
            return original(repo, *args)

        monkeypatch.setattr(module, "issue_tool_confirmation", change_before_issuing)
        result = client.post(
            f"/api/v2/runs/{rid}/confirmations/{pending['id']}",
            headers=csrf,
            json={
                "approved": True,
                "reviewer": "审核员",
                "args_sha": pending["args_sha"],
                "resource_version": pending["resource_version"],
            },
        )
        assert result.status_code == 409 and result.json()["detail"]["code"] == "RESOURCE_CHANGED"
        with Session(contexts[0].repo.engine) as session:
            assert session.exec(select(ToolCallRow)).all() == []


def test_parallel_confirmation_consumes_one_nonce_and_activates_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from sqlmodel import select

    from loanreview.store.agent_models import ToolConfirmationRow

    from .test_assets import seed_policy

    contexts = []

    async def executor(context):
        contexts.append(context)
        run, _, _ = seed_policy(context)
        return RunResult("awaiting_human", context.case_id, run.run_id)

    with TestClient(create_app(configuration(tmp_path), runtime=None, executor=executor)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        pending = client.post(
            f"/api/v2/runs/{rid}/policies/P-0001/activate", headers=csrf, json={"expected_version": 1}
        ).json()
        body = {
            "approved": True,
            "reviewer": "独立审核员",
            "args_sha": pending["args_sha"],
            "resource_version": pending["resource_version"],
        }
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(client.post, f"/api/v2/runs/{rid}/confirmations/{pending['id']}", headers=csrf, json=body)
                for _ in range(2)
            ]
            assert sorted(future.result().status_code for future in futures) == [200, 409]
        with Session(contexts[0].repo.engine) as session:
            nonces = session.exec(select(ToolConfirmationRow)).all()
            assert len(nonces) == 1 and nonces[0].consumed
        assert contexts[0].repo.policies()[0].status == "ACTIVE"


@pytest.mark.parametrize("tool", ["decision_record", "report_finalize"])
def test_web_confirmation_dispatch_does_not_block_another_session(tmp_path, monkeypatch, tool):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from loanreview.mcp_server.agent_service import AgentReviewService

    contexts, findings = [], []

    async def executor(context):
        contexts.append(context)
        run, finding = seed_finding(context)
        findings.append(finding)
        return RunResult("awaiting_human", context.case_id, run.run_id)

    app = create_app(configuration(tmp_path), runtime=None, executor=executor)
    entered, release = threading.Event(), threading.Event()
    original = AgentReviewService.dispatch

    def blocked(self, called_tool, *args, **kwargs):
        if called_tool == tool:
            entered.set()
            assert release.wait(timeout=5), "test release was not signalled"
        return original(self, called_tool, *args, **kwargs)

    with TestClient(app) as client:
        first_csrf = login(client)
        first_cookie = client.cookies.get("lr_session")
        rid = request_run(client, first_csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        arguments = {} if tool == "report_finalize" else {
            "finding_id": findings[0].finding_id,
            "action": "REQUEST_DOCS",
            "comment": "合成协议测试补证",
            "promote_to_policy": False,
        }
        pending = client.post(
            f"/api/v2/runs/{rid}/actions", headers=first_csrf,
            json={"tool": tool, "arguments": arguments},
        ).json()
        client.cookies.clear()
        login(client)
        assert client.cookies.get("lr_session") != first_cookie
        monkeypatch.setattr(AgentReviewService, "dispatch", blocked)
        body = {
            "approved": True, "reviewer": "测试审核员",
            "args_sha": pending["args_sha"], "resource_version": pending["resource_version"],
        }
        endpoint = f"/api/v2/runs/{rid}/confirmations/{pending['id']}"
        with ThreadPoolExecutor(max_workers=2) as pool:
            confirming = pool.submit(
                client.post, endpoint, headers={**first_csrf, "Cookie": f"lr_session={first_cookie}"}, json=body,
            )
            try:
                assert entered.wait(timeout=3)
                reading = pool.submit(client.get, "/api/v2/runs")
                assert reading.result(timeout=0.5).status_code == 200
                assert not confirming.done() and not release.is_set()
                assert client.get("/api/v2/health").status_code == 200
            finally:
                release.set()
            # The fixture intentionally lacks a complete review and must still be rejected.
            assert confirming.result(timeout=3).status_code == 409
        assert client.post(
            endpoint, headers={**first_csrf, "Cookie": f"lr_session={first_cookie}"}, json=body,
        ).status_code == 409
