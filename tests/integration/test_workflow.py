from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from loanreview.api.app import create_app
from loanreview.api.contracts import DecisionRequest
from loanreview.config import Settings
from loanreview.ingest.loader import load_case_bundle
from loanreview.ingest_zip import unpack_materials
from loanreview.pipeline.orchestrator import run_case
from loanreview.schemas import FindingStatus
from loanreview.store.db import transaction
from loanreview.store.models import InvoiceRow
from loanreview.store.repository import Conflict, Repository


def finish_human(repo: Repository, case_id: str):
    for finding in repo.findings(case_id):
        if finding.status == FindingStatus.NEEDS_HUMAN:
            repo.decide(finding.finding_id, DecisionRequest(action="OVERRIDE_PASS", comment="测试审核员核对模拟原件"))
    repo.adjudication_complete(case_id)


def test_end_to_end_review_adjudicate_finalize_and_immutable_history(repository: Repository):
    run_case(repository, "dev-001")
    assert repository.detail("dev-001").case.status == "awaiting_human"
    with pytest.raises(Conflict):
        repository.finalize("dev-001")
    findings = repository.findings("dev-001")
    assert len({f.check_id for f in findings}) == 20
    assert sum(f.check_id == "C-CON-005" for f in findings) == 9
    finish_human(repository, "dev-001")
    assert repository.report("dev-001").verdict.value == "approve"
    repository.finalize("dev-001")
    repository.finalize("dev-001")
    assert repository.detail("dev-001").case.status == "decided"
    assert len(repository.findings("dev-001", current=False)) > len(findings)
    with pytest.raises(IntegrityError), transaction(repository.engine) as session:
        session.connection().exec_driver_sql("DELETE FROM findings")


def test_stale_decision_and_concurrent_run_are_rejected(repository: Repository):
    def start():
        try:
            return repository.begin_run("dev-001").run_id
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: start(), range(2)))
    assert sum(result is not None for result in outcomes) == 1
    repository.fail_run(next(r for r in outcomes if r), "injected interruption")
    run_case(repository, "dev-001")
    finding = next(f for f in repository.findings("dev-001") if f.status == FindingStatus.NEEDS_HUMAN)
    request = DecisionRequest(action="REQUEST_DOCS", comment="请补充清晰的签章页")
    repository.decide(finding.finding_id, request)
    with pytest.raises(Conflict):
        repository.decide(finding.finding_id, request)
    assert repository.report("dev-001").missing_docs


def test_invoice_registry_conflict_checked_at_finalization(repository: Repository):
    run_case(repository, "dev-001")
    finish_human(repository, "dev-001")
    invoice = repository.facts("dev-001").invoices[0]
    with transaction(repository.engine) as session:
        session.add(InvoiceRow(invoice_no=invoice.invoice_no.value, case_id="racing-case", amount="1"))
    with pytest.raises(Conflict):
        repository.finalize("dev-001")
    assert repository.detail("dev-001").case.status == "drafted"


def test_rejected_report_does_not_consume_invoice(repository: Repository):
    repository.import_case(load_case_bundle("data/dev/dev-016"), Path("data/dev/dev-016").resolve())
    run_case(repository, "dev-016")
    finish_human(repository, "dev-016")
    assert repository.report("dev-016").verdict.value == "reject"
    repository.finalize("dev-016")
    with transaction(repository.engine) as session:
        assert not session.exec(select(InvoiceRow).where(InvoiceRow.case_id == "dev-016")).all()


def test_restart_recovers_running_case(repository: Repository):
    repository.begin_run("dev-001")
    repository.recover_interrupted_runs()
    assert repository.detail("dev-001").case.status == "failed"
    run_case(repository, "dev-001")
    assert repository.report("dev-001").findings


def test_event_cursor_and_fallback_not_mislabeled(repository: Repository):
    run_case(repository, "dev-001", mode="swarm")
    events = repository.events("dev-001")
    assert any(e.detail.get("effective_mode") == "pipeline" for e in events)
    assert repository.report("dev-001").orchestration == "pipeline"
    assert repository.events("dev-001", events[-1].id) == []


def test_api_validations_and_upload(tmp_path: Path):
    config = Settings(
        db_url=f"sqlite:///{tmp_path}/db.sqlite",
        var_dir=tmp_path / "var",
        data_dir=Path("data"),
        entrusted_payment_threshold="500000",
    )
    with TestClient(create_app(config)) as client:
        assert client.get("/api/health").json()["capabilities"]["swarm"] is False
        assert client.post("/api/cases", json={"sample": "../../test"}).status_code == 422
        assert (
            client.post(
                "/api/cases", json={"sample": "dev-001"}, headers={"origin": "https://evil.example"}
            ).status_code
            == 403
        )
        assert client.post("/api/cases", json={"sample": "dev-001"}).status_code == 201
        assert client.post("/api/cases/dev-001/finalize").status_code == 409
        archive = tmp_path / "materials.zip"
        with ZipFile(archive, "w") as output:
            output.write("data/dev/dev-001/docs/01-credit_approval-unknown.pdf", "docs/credit_approval.pdf")
        with archive.open("rb") as stream:
            response = client.post(
                "/api/cases",
                files={"file": ("materials.zip", stream, "application/zip")},
                data={"review_date": "2026-09-10"},
            )
        assert response.status_code == 201, response.text
        assert response.json()["case"]["review_date"] == "2026-09-10"


def test_archive_rejects_traversal_before_extracting(tmp_path: Path):
    archive = tmp_path / "attack.zip"
    with ZipFile(archive, "w") as output:
        output.writestr("../escape.pdf", b"fake")
    with pytest.raises(ValueError):
        unpack_materials(archive, tmp_path / "import")
    assert not (tmp_path / "escape.pdf").exists()
