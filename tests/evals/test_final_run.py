"""End-to-end lifecycle of final coordination on ten hand-authored temporary PDFs.

The clock and model runner are injected only in tests. No external service or
project held-out corpus is used, and no quality conclusion is inferred from mocks.
"""

import asyncio
import hashlib
import io
import json
import shutil
from contextlib import suppress
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from pypdf import PdfWriter

from evals import final, final_run
from evals.final_artifacts import _CHECKS
from loanreview.config import ModelEndpoint
from loanreview.config import Settings as ServiceSettings
from loanreview.harness.run_case import RunResult
from loanreview.harness.settings import Settings as RuntimeSettings
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.db import transaction
from loanreview.store.models import RunRow
from scripts.package_delivery import REQUIRED, package


def write(path, content):
    path.write_text(json.dumps(content, sort_keys=True))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(final, "utc_now", lambda: datetime(2026, 12, 20, tzinfo=UTC))
    root = tmp_path / "source"
    root.mkdir()
    for name in REQUIRED:
        (root / name).write_text("synthetic fixture\n")
    delivery = package(root, tmp_path / "delivery")
    revision = "source-sha256:" + delivery["archive_sha256"]
    sealed = tmp_path / "synthetic-heldout"
    sealed.mkdir()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = io.BytesIO()
    writer.write(output)
    rows = []
    for index in range(1, 11):
        case_id = f"fixture-{index:03d}"
        case = sealed / case_id
        (case / "docs").mkdir(parents=True)
        (case / "docs/01.pdf").write_bytes(output.getvalue())
        digest = sha(case / "docs/01.pdf")
        write(case / "manifest.json", {
            "schema": "synthetic-manifest-v2", "synthetic": True, "case_id": case_id,
            "review_date": "2026-09-10", "seed": index, "files": [{"file": "01.pdf", "sha256": digest,
            "pages": 1, "scanned_pages": [], "doc_id": "doc-1", "doc_type": "other", "version": "unknown"}],
        })
        write(case / "facts_truth.json", {"case_id": case_id, "review_date": "2026-09-10", "documents": [{
            "doc_id": "doc-1", "case_id": case_id, "doc_type": "other", "file_name": "01.pdf",
            "sha256": digest, "pages": 1}], "invoice_registry": [{"invoice_no": "ANSWER-ONLY",
            "case_id": "MUST-NOT-INJECT", "amount_with_tax": "1"}]})
        write(case / "ground_truth.json", {"schema_version": "synthetic-ground-truth-v2", "synthetic": True,
            "case_id": case_id, "split": "test", "scenario": "ANSWER-ONLY", "injected_defects": [],
            "review_date": "2026-09-10", "expected_verdict": "approve", "expected_findings": [
                {"check_id": key, "status": "pass"} for key in sorted(_CHECKS)]})
        write(case / "render_log.json", {})
        write(case / "evaluation_context.json", {"synthetic": True, "entrusted_payment_threshold": "500000",
            "invoice_registry": [{"invoice_no": "EXPLICIT-HISTORY", "case_id": "original-case",
                                  "amount_with_tax": "2"}],
            "allow_invoice_deferral": True})
        rows.append({"case_id": case_id, "files": {str(path.relative_to(case)): sha(path)
                                                  for path in case.rglob("*") if path.is_file()}})
    write(sealed / "final_manifest.json", {"schema": "synthetic-final-manifest-v1", "synthetic": True,
        "split": "test", "revision": revision, "cases": rows})
    alias = {"provider": "OpenAI", "api_base": "https://synthetic.invalid/v1",
             "api_key": "synthetic-never-used", "model": "offline-fixture"}
    args = dict(directory=sealed, out_dir=tmp_path / "results", confirmed=True, reviewer="夹具审核员",
                revision=revision, source_package=tmp_path / "delivery" / delivery["archive"], source_root=root,
                runtime=RuntimeSettings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias),
                service=ServiceSettings(_env_file=None, llm_enabled=True,
                    lr_model_judge=ModelEndpoint(**alias), lr_model_vlm=ModelEndpoint(**alias)))

    class Process:
        def __init__(self, home, *, allowed_roots, port, llm_enabled, service_settings):
            self.port, self.database = 12345, home / "review.db"
            assert llm_enabled and service_settings.llm_enabled
            assert service_settings.llm_model_main == "offline-fixture"
            assert service_settings.ocr_backend == "vlm"
            assert allowed_roots == [home.parent / "review_inputs"]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(final_run, "McpProcess", Process)
    return args


async def observed_failure(case_dir, *, repo, out_dir, settings, officer):
    case_id = open_agent_case(repo, case_dir)
    facts = repo.facts(case_id)
    assert facts.entrusted_payment_threshold == Decimal("500000")
    assert facts.allow_invoice_deferral is True
    assert [(item.invoice_no, item.case_id) for item in facts.invoice_registry] == [
        ("EXPLICIT-HISTORY", "original-case")]
    assert {path.name for path in case_dir.iterdir()} == {"docs", "manifest.json"}
    run = begin_agent_run(repo, case_id)
    with transaction(repo.engine) as session:
        row = session.get(RunRow, run.run_id)
        row.tokens_in, row.tokens_out = 17, 5
        session.add(row)
    folder = out_dir / run.run_id
    folder.mkdir()
    trajectory = folder / "trajectory.jsonl"
    write(trajectory, {"kind": "model_call", "data": {"input_tokens": 17, "output_tokens": 5}})
    raise RuntimeError("synthetic interruption; do not expose synthetic-never-used")


def test_ten_isolated_attempts_preserve_context_and_incurred_usage(setup, monkeypatch):
    monkeypatch.setattr(final_run, "run_case", observed_failure)
    path, report = asyncio.run(final_run.evaluate_final(**setup))
    assert path.is_file() and len(report["cases"]) == 10
    assert report["attempt"]["consumed"] and report["gate"]["passed"] is False
    assert report["summary"]["tokens_in"]["sum"] == 170
    assert report["summary"]["tokens_out"]["sum"] == 50
    assert all(row["run"]["model_executed"] for row in report["cases"])
    assert all(row["evaluation_context_sha256"] for row in report["cases"])
    assert "synthetic-never-used" not in path.read_text()
    assert (setup["directory"] / ".opened").is_file()
    with pytest.raises(final.FinalGuardError):
        asyncio.run(final_run.evaluate_final(**{**setup, "out_dir": setup["out_dir"].parent / "retry"}))


@pytest.mark.parametrize("failure", ["metrics", "source", "cancel"])
def test_interrupted_sequence_keeps_observed_case_and_consumed_marker(setup, monkeypatch, failure):
    async def run(*args, **kwargs):
        with suppress(RuntimeError):
            await observed_failure(*args, **kwargs)
        if failure == "cancel":
            raise asyncio.CancelledError()
        if failure == "source":
            (setup["source_root"] / "README.md").write_text("changed during run")
        return RunResult(status="failed", case_id=None, tokens_in=17, tokens_out=5, model_executed=True)

    monkeypatch.setattr(final_run, "run_case", run)
    if failure == "metrics":
        original = Path.write_text

        def broken(path, *args, **kwargs):
            if path.name == "metrics.json":
                raise OSError("synthetic failed metrics write")
            return original(path, *args, **kwargs)

        monkeypatch.setattr(Path, "write_text", broken)
    if failure == "cancel":
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(final_run.evaluate_final(**setup))
        report = json.loads((setup["out_dir"] / "report.json").read_text())
    else:
        _, report = asyncio.run(final_run.evaluate_final(**setup))
    assert report["gate"]["passed"] is False
    assert report["attempt"]["failure_code"]
    assert len(report["cases"]) == 10
    assert report["cases"][0]["run"]["tokens_in"] == 17
    assert report["cases"][0]["run"]["tokens_out"] == 5
    assert report["cases"][0]["run"]["model_executed"] is True
    assert all(row["run"]["model_executed"] is False for row in report["cases"][1:])
    assert (setup["directory"] / ".opened").is_file()


def test_invalid_count_consumes_attempt_but_starts_no_runner(setup, monkeypatch):
    manifest = setup["directory"] / "final_manifest.json"
    document = json.loads(manifest.read_text())
    document["cases"] = document["cases"][:1]
    write(manifest, document)
    for path in setup["directory"].iterdir():
        if path.is_dir() and path.name != "fixture-001":
            shutil.rmtree(path)

    async def forbidden(*args, **kwargs):
        raise AssertionError("invalid count must not start SDK")

    monkeypatch.setattr(final_run, "run_case", forbidden)
    _, report = asyncio.run(final_run.evaluate_final(**setup))
    assert report["attempt"]["failure_code"] == "invalid_case_count"
    assert report["execution"] == "not_run"
    assert (setup["directory"] / ".opened").exists()


def test_source_inside_sealed_is_rejected_without_read_or_marker(setup, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("sealed source package must not be opened")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(final_run, "verify_frozen_source", forbidden)
    with pytest.raises(final.FinalGuardError) as caught:
        asyncio.run(final_run.evaluate_final(**{**setup,
            "source_package": setup["directory"] / "fixture-001/facts_truth.json"}))
    assert caught.value.code == "source_overlaps_sealed"
    assert not (setup["directory"] / ".opened").exists()


def test_source_change_pre_reservation_does_not_consume_attempt(setup):
    (setup["source_root"] / "README.md").write_text("changed before execution")
    with pytest.raises(final.FinalGuardError) as caught:
        asyncio.run(final_run.evaluate_final(**setup))
    assert caught.value.code == "source_package_mismatch"
    assert not (setup["directory"] / ".opened").exists()
