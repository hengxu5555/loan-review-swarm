from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from loanreview.api.app import create_app
from loanreview.api.contracts import DecisionRequest
from loanreview.ingest.loader import load_case_bundle
from loanreview.pipeline.orchestrator import run_case
from loanreview.store.db import transaction
from loanreview.store.models import RunRow
from loanreview.store.repository import Conflict, Repository

CHANGE = {
    "section": "method",
    "action": "append",
    "content": "核对签章前先定位签署页并记录原文坐标。",
    "target": "experience_notes",
}


def decision_source(repo: Repository):
    run = run_case(repo, "dev-001")
    finding = next(item for item in repo.findings("dev-001") if item.status == "needs_human")
    decision = repo.decide(
        finding.finding_id, DecisionRequest(action="OVERRIDE_PASS", comment="测试审核员已核对模拟签署页")
    )
    return run, decision.decision


def test_http_draft_review_history_and_no_rule_effect(repository: Repository):
    assert repository.skill_experiences() == []
    run, decision = decision_source(repository)
    app = create_app(repository.settings)
    with TestClient(app) as client:
        assert client.get("/api/skill-experiences").json() == {"items": [], "count": 0}
        sources = client.get("/api/skill-experiences/decision-sources").json()["items"]
        assert sources[0]["decision_id"] == decision.decision_id
        body = {"decision_id": decision.decision_id, "skill_id": "lr-contract", "change": CHANGE}
        assert client.post("/api/skill-experiences/from-decision", json={**body, "source": "sdk"}).status_code == 422
        response = client.post("/api/skill-experiences/from-decision", json=body)
        assert response.status_code == 201, response.text
        item = response.json()
        assert item["source"] == "human_decision" and item["run_id"] == run.run_id and item["version"] == 1
        url = "/api/skill-experiences/" + item["id"]
        assert (
            client.post(
                url + "/approve", json={"reviewer": " ", "reason": "核对完成", "expected_version": 1}
            ).status_code
            == 422
        )
        before = [f.model_dump() for f in repository.findings("dev-001")]
        for action, version, status in [("approve", 1, "active"), ("retire", 2, "retired"), ("activate", 3, "active")]:
            response = client.post(
                url + "/" + action,
                json={
                    "reviewer": "测试审批员",
                    "reason": "仅批准方法建议，不改变规则结论",
                    "expected_version": version,
                },
            )
            assert response.status_code == 200, response.text
            assert response.json()["status"] == status and response.json()["version"] == version + 1
        assert [f.model_dump() for f in repository.findings("dev-001")] == before
        assert len(client.get(url + "/history").json()["items"]) == 4
        assert client.get("/api/runs/" + run.run_id + "/skill-experiences").json()["items"] == []
        assert (
            client.post(
                url + "/reject", json={"reviewer": "测试审批员", "reason": "重复审批", "expected_version": 4}
            ).status_code
            == 409
        )
    with pytest.raises(IntegrityError), transaction(repository.engine) as session:
        session.connection().exec_driver_sql("DELETE FROM skill_experiences")


def test_concurrent_approval_and_frozen_next_run(repository: Repository):
    original, decision = decision_source(repository)
    draft = repository.propose_skill_from_decision(decision.decision_id, "lr-contract", CHANGE)

    def approve():
        try:
            return repository.review_skill_experience(draft.id, "approve", "测试审批员", "核对完成", 1)
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: approve(), range(2)))
    assert sum(item is not None for item in outcomes) == 1
    assert repository.approved_skill_experiences(run_id=original.run_id) == []
    path = Path("data/dev/dev-002").resolve()
    repository.import_case(load_case_bundle(path), path)
    next_run = repository.begin_run("dev-002")
    frozen = repository.skill_experience_snapshot(next_run.run_id)
    assert [(i.id, i.version) for i in frozen.items] == [(draft.id, 2)]
    assert repository.approved_skill_experiences("lr-payment", next_run.run_id) == []
    repository.review_skill_experience(draft.id, "retire", "测试审批员", "暂停后续应用", 2)
    assert repository.approved_skill_experiences() == []
    assert repository.skill_experience_snapshot(next_run.run_id) == frozen
    with pytest.raises(IntegrityError), transaction(repository.engine) as session:
        session.connection().exec_driver_sql("DELETE FROM skill_experience_snapshots")


def test_sdk_source_requires_live_or_completed_swarm_and_append_only(repository: Repository, monkeypatch):
    with pytest.raises(ValueError):
        repository.propose_skill_experience("nonexistent", "lr-chief", "无真实来源", CHANGE)
    monkeypatch.setattr("loanreview.swarm.runner.is_available", lambda settings: True)
    run = repository.begin_run("dev-001", "swarm")
    with pytest.raises(ValueError):
        repository.propose_skill_experience(run.run_id, "lr-chief", "SDK回调测试", {**CHANGE, "action": "replace"})
    draft = repository.propose_skill_experience(run.run_id, "lr-chief", "SDK回调测试", CHANGE, score=0.5)
    assert draft.status == "proposed" and draft.case_id == "dev-001" and draft.source == "sdk"
    assert repository.approved_skill_experiences() == []
    with transaction(repository.engine) as session:
        row = session.get(RunRow, run.run_id)
        row.status = "failed"
        session.add(row)
    with pytest.raises(ValueError):
        repository.propose_skill_experience(run.run_id, "lr-chief", "失败运行的迟到回调", CHANGE)


def test_rejection_is_audited_and_cannot_be_activated(repository: Repository):
    _, decision = decision_source(repository)
    draft = repository.propose_skill_from_decision(decision.decision_id, "lr-chief", CHANGE)
    rejected = repository.review_skill_experience(draft.id, "reject", "测试审批员", "适用范围不足", 1)
    assert rejected.status == "rejected" and rejected.version == 2
    assert repository.skill_experience_history(draft.id)[0] == draft
    with pytest.raises(Conflict):
        repository.review_skill_experience(draft.id, "activate", "测试审批员", "不能绕过拒绝", 2)
