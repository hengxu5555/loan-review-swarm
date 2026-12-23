"""An actual-PDF workflow through API, repository, human decision and policy lifecycle."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from datagen.generate import base_documents, render_document
from loanreview.api.app import create_app
from loanreview.config import Settings


def _materials(root: Path, case_id: str, serial: int) -> None:
    case_root = root / "dev" / case_id
    (case_root / "docs").mkdir(parents=True)
    for document in base_documents(case_id, serial):
        if document["doc_type"] == "invoice":
            document["fields"]["items.0.name"] = "热轧卷板"
        render_document(case_root / "docs" / document["file_name"], document, case_id, 0)
    (case_root / "case.json").write_text(json.dumps({"case_id": case_id, "review_date": "2026-09-10"}))


def _review(client: TestClient, case_id: str) -> list[dict]:
    imported = client.post("/api/cases", json={"sample": case_id})
    assert imported.status_code == 201, imported.text
    reviewed = client.post(f"/api/cases/{case_id}/review", json={"mode": "pipeline"})
    assert reviewed.status_code == 202, reviewed.text
    response = client.get(f"/api/cases/{case_id}/findings")
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_human_policy_dryrun_activation_chain_and_retirement(tmp_path: Path) -> None:
    data = tmp_path / "data"
    for serial, case_id in enumerate(("dev-901", "dev-902", "dev-903"), 901):
        _materials(data, case_id, serial)
    config = Settings(
        db_url=f"sqlite:///{tmp_path / 'workflow.db'}",
        data_dir=data,
        var_dir=tmp_path / "var",
        entrusted_payment_threshold=Decimal("500000"),
    )
    app = create_app(config)
    with TestClient(app) as client:
        findings = _review(client, "dev-901")
        original = next(f for f in findings if f["check_id"] == "C-USE-002")
        assert original["status"] == "needs_human"
        response = client.post(
            f"/api/findings/{original['finding_id']}/decisions",
            json={
                "reviewer": "模拟审核员",
                "action": "OVERRIDE_PASS",
                "comment": "已人工核对热轧卷板属于本次采购钢材。",
                "promote_to_policy": True,
            },
        )
        assert response.status_code == 200, response.text
        proposed = response.json()["policy"]
        assert proposed and proposed["status"] == "PROPOSED" and proposed["version"] == 1
        policy_id = proposed["policy_id"]
        dry_run = client.post(f"/api/policies/{policy_id}/dry-run")
        assert dry_run.status_code == 200, dry_run.text
        assert {"case_id": "dev-901", "before": "needs_human", "after": "pass"} in dry_run.json()["items"]
        assert app.state.repository.policies()[0].status == "PROPOSED"
        stale = client.post(
            f"/api/policies/{policy_id}/activate", json={"reviewer": "模拟审核员", "expected_version": 2}
        )
        assert stale.status_code == 409
        activated = client.post(
            f"/api/policies/{policy_id}/activate", json={"reviewer": "模拟审核员", "expected_version": 1}
        )
        assert activated.status_code == 200, activated.text
        assert activated.json()["status"] == "ACTIVE"

        second = _review(client, "dev-902")
        current = next(f for f in second if f["check_id"] == "C-USE-002")
        assert current["status"] == "pass" and current["producer"]["kind"] == "policy"
        assert current["policy_refs"] == [f"{policy_id}@1"]
        history = client.get("/api/cases/dev-902/findings?current=false").json()["items"]
        parent = next(f for f in history if f["finding_id"] == current["supersedes"])
        assert parent["status"] == "needs_human" and parent["subject_key"] == current["subject_key"]
        assert parent["finding_id"] not in {f["finding_id"] for f in second}
        assert app.state.repository.policies()[0].hit_count == 1

        # A new draft is a new version; a stale approval must not activate an unseen edit.
        revised = activated.json()
        revised.update(status="PROPOSED", approved_by=None, approved_at=None, title="同一窄范围条件第二版")
        saved = client.post("/api/policies", json=revised)
        assert saved.status_code == 200, saved.text
        assert saved.json()["version"] == 2
        stale = client.post(
            f"/api/policies/{policy_id}/activate", json={"reviewer": "模拟审核员", "expected_version": 1}
        )
        assert stale.status_code == 409
        retired = client.post(
            f"/api/policies/{policy_id}/retire", json={"reviewer": "模拟审核员", "expected_version": 2}
        )
        assert retired.status_code == 200, retired.text
        assert not app.state.repository.policies(active_only=True)

        third = _review(client, "dev-903")
        assert next(f for f in third if f["check_id"] == "C-USE-002")["status"] == "needs_human"
        preserved = client.get("/api/cases/dev-902/findings").json()["items"]
        assert next(f for f in preserved if f["check_id"] == "C-USE-002")["policy_refs"] == [f"{policy_id}@1"]
