import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from loanreview.harness.run_case import RunResult
from loanreview.schemas import HumanDecision, Policy
from loanreview.store.models import DecisionRow, PolicyRow, RunRow
from loanreview.web.app import create_app

from .test_confirmations import seed_finding
from .test_core import configuration, login, request_run, wait_for


def seed_policy(context, *, promote=True):
    run, finding = seed_finding(context)
    decision = HumanDecision(
        case_id=context.case_id,
        finding_id=finding.finding_id,
        reviewer="夹具审核员",
        action="OVERRIDE_PASS",
        comment="独立协议测试，非模型效果",
        promote_to_policy=promote,
    )
    policy = Policy(
        policy_id="P-0001",
        check_id="C-USE-002",
        title="合成待批准口径",
        when={
            "all": [
                {"path": "loan_contracts[*].purpose.value", "op": "eq", "value": "原材料采购"},
                {"path": "invoices[*].items[*].name.value", "op": "eq", "value": "热轧钢板"},
                {"path": "trade_contracts[*].subject.value", "op": "eq", "value": "钢材采购"},
            ]
        },
        effect="pass",
        rationale="仅为审批协议测试构造的明确范围",
        source_decision_ids=[decision.decision_id],
        created_by="fixture",
    )
    with Session(context.repo.engine) as session:
        session.add(
            DecisionRow(
                decision_id=decision.decision_id,
                case_id=decision.case_id,
                finding_id=decision.finding_id,
                payload=decision.model_dump_json(),
            )
        )
        session.add(
            PolicyRow(policy_id=policy.policy_id, version=1, status=policy.status, payload=policy.model_dump_json())
        )
        session.commit()
    return run, policy, decision


def test_policy_confirmation_experience_review_and_reuse(tmp_path):
    contexts = []

    async def execute(context):
        contexts.append(context)
        if context.record.request.get("inherit_run_id"):
            from loanreview.store.agent_store import begin_agent_run

            run = begin_agent_run(context.repo, context.case_id)
        else:
            run, _, decision = seed_policy(context)
            context.repo.propose_skill_from_decision(
                decision.decision_id,
                "lr-payment",
                {"section": "method", "content": "先核查原文证据再说明用途判断，不能改变规则结论。"},
            )
        return RunResult("awaiting_human", context.case_id, run.run_id)

    with TestClient(create_app(configuration(tmp_path), executor=execute)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        base = f"/api/v2/runs/{rid}"
        assert client.get(base + "/policies").json()["count"] == 1
        confirmation = client.post(
            base + "/policies/P-0001/activate", headers=csrf, json={"expected_version": 1}
        ).json()
        assert (
            client.post(
                base + f"/confirmations/{confirmation['id']}",
                headers=csrf,
                json={
                    "approved": True,
                    "reviewer": "测试审核员",
                    "args_sha": confirmation["args_sha"],
                    "resource_version": confirmation["resource_version"],
                },
            ).status_code
            == 200
        )
        policy = client.get(base + "/policies").json()["items"][0]
        assert policy["status"] == "ACTIVE"
        experiences = client.get(base + "/experiences").json()["items"]
        eid = experiences[0]["id"]
        review = {"reviewer": "方法审核员", "reason": "只允许调查步骤与表述", "expected_version": 1}
        assert client.post(base + f"/experiences/{eid}/approve", headers=csrf, json=review).json()["status"] == "active"
        assert client.post(base + f"/experiences/{eid}/approve", headers=csrf, json=review).status_code == 409
        next_run = client.post(
            "/api/v2/runs",
            headers=csrf,
            json={"sample_id": "dev-002", "review_date": "2026-09-10", "mode": "team", "inherit_run_id": rid},
        )
        assert next_run.status_code == 202
        nid = next_run.json()["id"]
        wait_for(client, nid, {"awaiting_human"})
        assert client.get(f"/api/v2/runs/{nid}/policies").json()["items"][0]["status"] == "ACTIVE"
        proof = json.loads((contexts[-1].record.home / "inherited-assets.json").read_text())
        assert proof["policies"][0]["source_decisions"][0]["promote_to_policy"] is True
        with Session(contexts[-1].repo.engine) as session:
            run = session.exec(select(RunRow)).first()
            assert "P-0001" in run.policy_snapshot
        history = client.get(base + f"/experiences/{eid}/history").json()
        assert history["count"] == 2
        preview = client.post(base + "/policies/P-0001/dry-run", headers=csrf)
        assert preview.status_code == 200 and preview.json()["scope"] == "session_history"


def test_assets_empty_and_reset_removes_only_owned_run(tmp_path):
    async def execute(context):
        return RunResult("awaiting_human", context.case_id)

    app = create_app(configuration(tmp_path), executor=execute)
    with TestClient(app) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        assert client.get(f"/api/v2/runs/{rid}/policies").json()["items"] == []
        assert client.get(f"/api/v2/runs/{rid}/experiences").json()["items"] == []
        sentinel = tmp_path / "do-not-delete"
        sentinel.write_text("keep")
        cookie = client.cookies.get("lr_session")
        client.cookies.clear()
        other = login(client)
        assert (
            client.post(
                "/api/v2/runs",
                headers=other,
                json={"sample_id": "dev-001", "mode": "team", "review_date": "2026-09-10", "inherit_run_id": rid},
            ).status_code
            == 404
        )
        assert client.post(f"/api/v2/runs/{rid}/reset", headers=other).status_code == 404
        client.cookies.clear()
        client.cookies.set("lr_session", cookie, path="/api/v2")
        assert client.post(f"/api/v2/runs/{rid}/reset", headers=csrf).json() == {"reset": True, "id": rid}
        assert client.get(f"/api/v2/runs/{rid}").status_code == 404 and sentinel.read_text() == "keep"


def test_unapproved_or_invalid_source_policy_never_inherits(tmp_path):
    contexts = []

    async def execute(context):
        contexts.append(context)
        if not context.record.request.get("inherit_run_id"):
            run, _, _ = seed_policy(context, promote=False)
            # Deliberately malformed fixture, impossible via the guarded approve API.
            with Session(context.repo.engine) as session:
                row = session.get(PolicyRow, ("P-0001", 1))
                policy = Policy.model_validate_json(row.payload).model_copy(
                    update={"status": "ACTIVE", "approved_by": "fixture"}
                )
                row.status, row.payload = "ACTIVE", policy.model_dump_json()
                session.add(row)
                session.commit()
            return RunResult("awaiting_human", context.case_id, run.run_id)
        return RunResult("awaiting_human", context.case_id)

    with TestClient(create_app(configuration(tmp_path), executor=execute)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        response = client.post(
            "/api/v2/runs",
            headers=csrf,
            json={"sample_id": "dev-002", "review_date": "2026-09-10", "inherit_run_id": rid},
        )
        wait_for(client, response.json()["id"], {"failed"})
        assert len(contexts) == 1


@pytest.mark.parametrize("status", ["PROPOSED", "RETIRED"])
def test_draft_and_retired_policy_are_not_inherited(tmp_path, status):
    async def execute(context):
        from loanreview.store.agent_store import begin_agent_run

        if context.record.request.get("inherit_run_id"):
            run = begin_agent_run(context.repo, context.case_id)
        else:
            run, policy, _ = seed_policy(context)
            with Session(context.repo.engine) as session:
                row = session.get(PolicyRow, (policy.policy_id, 1))
                row.status = status
                row.payload = policy.model_copy(update={"status": status}).model_dump_json()
                session.add(row)
                session.commit()
        return RunResult("awaiting_human", context.case_id, run.run_id)

    with TestClient(create_app(configuration(tmp_path), executor=execute)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        result = client.post(
            "/api/v2/runs",
            headers=csrf,
            json={"sample_id": "dev-002", "review_date": "2026-09-10", "inherit_run_id": rid},
        )
        nid = result.json()["id"]
        wait_for(client, nid, {"awaiting_human"})
        assert client.get(f"/api/v2/runs/{nid}/policies").json()["items"] == []


def test_policy_preview_uses_frozen_baseline_not_later_catalog(tmp_path, monkeypatch):
    from loanreview.web import assets

    observations = []
    original = assets.evaluate_facts

    def observe(facts, policies, **kwargs):
        observations.append([p.policy_id for p in policies])
        return original(facts, policies, **kwargs)

    monkeypatch.setattr(assets, "evaluate_facts", observe)

    async def execute(context):
        run, policy, _ = seed_policy(context)
        later = policy.model_copy(update={"policy_id": "P-0002", "status": "ACTIVE", "approved_by": "fixture"})
        with Session(context.repo.engine) as session:
            session.add(
                PolicyRow(policy_id=later.policy_id, version=1, status=later.status, payload=later.model_dump_json())
            )
            session.commit()
        return RunResult("awaiting_human", context.case_id, run.run_id)

    with TestClient(create_app(configuration(tmp_path), executor=execute)) as client:
        csrf = login(client)
        rid = request_run(client, csrf).json()["id"]
        wait_for(client, rid, {"awaiting_human"})
        response = client.post(f"/api/v2/runs/{rid}/policies/P-0001/dry-run", headers=csrf)
        assert response.status_code == 200
        assert observations[0] == [] and observations[1] == ["P-0001"]
