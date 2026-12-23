"""Hand-authored temporary synthetic fixtures; never open a sealed project corpus."""

import hashlib
import io
import json
import os
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import SecretStr, ValidationError
from pypdf import PdfWriter

from evals import final
from evals import final_artifacts as module
from evals.artifacts import load_artifacts
from loanreview.schemas.evaluation import GroundTruthV2

AFTER_FREEZE = datetime(2026, 12, 20, tzinfo=UTC)
REVISION = "source-sha256:" + "a" * 64
CASE = "heldout-001"


def write_json(path: Path, value):
    path.write_text(json.dumps(value, sort_keys=True, ensure_ascii=False), encoding="utf-8")


def digest(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reindex(root: Path):
    files = {str(path.relative_to(root / CASE)): digest(path)
             for path in (root / CASE).rglob("*") if path.is_file()}
    payload = {"schema": "synthetic-final-manifest-v1", "synthetic": True, "split": "test",
               "revision": REVISION, "cases": [{"case_id": CASE, "files": files}]}
    write_json(root / "final_manifest.json", payload)
    return payload


@pytest.fixture
def package(tmp_path, monkeypatch):
    monkeypatch.setattr(final, "utc_now", lambda: AFTER_FREEZE)
    root = tmp_path / "synthetic-sealed"
    case = root / CASE
    (case / "docs").mkdir(parents=True)
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = io.BytesIO()
    writer.write(output)
    (case / "docs/01.pdf").write_bytes(output.getvalue())
    checksum = digest(case / "docs/01.pdf")
    doc = {"doc_id": "synthetic-document", "case_id": CASE, "doc_type": "other",
           "file_name": "01.pdf", "sha256": checksum, "pages": 1}
    write_json(case / "manifest.json", {"schema": "synthetic-manifest-v2", "synthetic": True,
        "case_id": CASE, "review_date": "2026-09-10", "seed": 123, "files": [{
            "file": "01.pdf", "sha256": checksum, "pages": 1, "scanned_pages": [],
            "doc_id": "synthetic-document", "doc_type": "other", "version": "unknown"}]})
    write_json(case / "facts_truth.json", {"case_id": CASE, "review_date": "2026-09-10", "documents": [doc],
        "invoice_registry": [{"invoice_no": "00000-FACTS-ONLY", "case_id": "do-not-inject", "amount_with_tax": "1"}]})
    write_json(case / "ground_truth.json", {"schema_version": "synthetic-ground-truth-v2", "synthetic": True,
        "case_id": CASE, "split": "test", "scenario": "ANSWER_ONLY_SCENARIO", "injected_defects": [],
        "review_date": "2026-09-10", "expected_verdict": "approve", "expected_findings": [
            {"check_id": key, "status": "pass"} for key in sorted(module._CHECKS)]})
    write_json(case / "render_log.json", {"01.pdf": {"secret_field": [{"page": 1, "line_text": "ANSWER_ONLY_TEXT"}]}})
    write_json(case / "evaluation_context.json", {"synthetic": True, "entrusted_payment_threshold": "500000.00",
        "invoice_registry": [{"invoice_no": "00000-HISTORY", "case_id": "original-historical-case",
                              "amount_with_tax": "2"}], "allow_invoice_deferral": False})
    write_json(case / "scenario.json", {"schema": "synthetic-scenario-v2", "scenario": "ANSWER_ONLY_SCENARIO"})
    reindex(root)
    alias = SimpleNamespace(provider="OpenAI", model="offline-unused", api_base="https://synthetic.invalid/v1",
                            api_key=SecretStr("never-requested"))
    reservation = final.reserve_attempt(root, confirmed=True, reviewer="临时夹具审核员", revision=REVISION,
        runtime=SimpleNamespace(main=alias, reader=alias, token_budget=10000, case_timeout_s=900),
        service=SimpleNamespace(llm_enabled=True, lr_model_judge=alias, lr_model_vlm=alias))
    return root, reservation


@pytest.mark.parametrize("entrypoint", ["manifest", "case", "view"])
def test_before_freeze_performs_no_filesystem_access(package, tmp_path, monkeypatch, entrypoint):
    _, reservation = package
    monkeypatch.setattr(final, "utc_now", lambda: datetime(2026, 11, 4, tzinfo=UTC))

    def forbidden(*args, **kwargs):
        raise AssertionError("before freeze must not read marker/index/material/answers")

    monkeypatch.setattr(os, "open", forbidden)
    monkeypatch.setattr(Path, "resolve", forbidden)
    with pytest.raises(final.FinalGuardError) as caught:
        if entrypoint == "manifest":
            module.load_final_manifest(reservation)
        elif entrypoint == "case":
            module.load_final_case(reservation, CASE)
        else:
            module.prepare_review_inputs(reservation, CASE, tmp_path / "output")
    assert caught.value.code == "before_freeze"


def test_pinned_loading_is_host_only_and_development_schema_still_rejects(package):
    root, reservation = package
    manifest = module.load_final_manifest(reservation)
    assert manifest.case_ids == (CASE,) and manifest.sha256 == digest(root / "final_manifest.json")
    artifacts = module.load_final_case(reservation, CASE, manifest=manifest)
    assert artifacts["truth"]["split"] == "test"
    assert artifacts["evaluation_context"]["invoice_registry"][0]["case_id"] == "original-historical-case"
    assert artifacts["facts"]["invoice_registry"][0]["case_id"] == "do-not-inject"
    with pytest.raises(ValidationError):
        GroundTruthV2.model_validate(artifacts["truth"])
    with pytest.raises(ValueError):
        load_artifacts(root / CASE)


def test_view_contains_only_byte_identical_docs_and_neutral_metadata(package, tmp_path):
    root, reservation = package
    manifest = module.load_final_manifest(reservation)
    view = module.prepare_review_inputs(reservation, CASE, tmp_path / "host", manifest=manifest)
    assert view.case_dir == tmp_path / "host/review_inputs" / CASE
    assert {str(path.relative_to(view.case_dir)) for path in view.case_dir.rglob("*") if path.is_file()} == {
        "manifest.json", "docs/01.pdf"}
    assert json.loads((view.case_dir / "manifest.json").read_text()) == {
        "case_id": CASE, "review_date": "2026-09-10"}
    assert (view.case_dir / "docs/01.pdf").read_bytes() == (root / CASE / "docs/01.pdf").read_bytes()
    assert view.provenance["split"] == "test" and view.provenance["source_case_id"] == CASE
    assert view.provenance["package_manifest_sha256"] == manifest.sha256
    assert view.source_hashes["docs/01.pdf"] == digest(view.case_dir / "docs/01.pdf")
    with pytest.raises(final.FinalGuardError) as caught:
        module.prepare_review_inputs(reservation, CASE, tmp_path / "host", manifest=manifest)
    assert caught.value.code == "view_exists"
    assert (root / ".opened").exists()


def test_runtime_registration_sees_no_truth_or_context(package, tmp_path):
    from loanreview.config import Settings
    from loanreview.store.agent_store import open_agent_case
    from loanreview.store.repository import Repository

    root, reservation = package
    view = module.prepare_review_inputs(reservation, CASE, tmp_path / "host")
    repo = Repository(Settings(_env_file=None, var_dir=tmp_path / "runtime", db_url=f"sqlite:///{tmp_path}/runtime.db",
                               lr_allowed_roots=str(view.case_dir.parent), llm_enabled=False, ocr_enabled=False))
    case_id = open_agent_case(repo, view.case_dir)
    facts = repo.facts(case_id)
    assert len(facts.documents) == 1 and facts.documents[0].sha256 == digest(root / CASE / "docs/01.pdf")
    assert facts.documents[0].doc_type.value == "other"
    assert facts.invoice_registry == [] and facts.entrusted_payment_threshold is None
    assert facts.review_date.isoformat() == "2026-09-10"


@pytest.mark.parametrize("mutation", ["format", "revision", "opened_at", "aliases", "retry", "extra", "marker_path"])
def test_reservation_marker_must_match(package, mutation):
    root, reservation = package
    path = root / ".opened"
    marker = json.loads(path.read_text())
    if mutation == "marker_path":
        reservation = replace(reservation, marker=root / "different")
    else:
        key = {"aliases": "required_aliases", "retry": "automatic_retry_allowed"}.get(mutation, mutation)
        marker[key] = True if mutation == "retry" else "changed"
        write_json(path, marker)
    with pytest.raises(final.FinalGuardError) as caught:
        module.load_final_manifest(reservation)
    assert caught.value.code == "invalid_reservation"


@pytest.mark.parametrize("target", ["docs/01.pdf", "ground_truth.json", "facts_truth.json", "manifest.json"])
def test_changed_case_file_cannot_be_used_or_copied(package, tmp_path, target):
    root, reservation = package
    manifest = module.load_final_manifest(reservation)
    path = root / CASE / target
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(final.FinalGuardError) as caught:
        module.prepare_review_inputs(reservation, CASE, tmp_path / "host", manifest=manifest)
    assert caught.value.code == "artifact_changed"
    assert not (tmp_path / "host").exists()


def test_replaced_index_cannot_redefine_frozen_hashes(package):
    root, reservation = package
    manifest = module.load_final_manifest(reservation)
    (root / CASE / "docs/01.pdf").write_bytes(b"%PDF-1.4\nchanged\n")
    reindex(root)
    with pytest.raises(final.FinalGuardError) as caught:
        module.load_final_case(reservation, CASE, manifest=manifest)
    assert caught.value.code == "artifact_changed"


@pytest.mark.parametrize("unsafe", ["../outside.pdf", "/outside.pdf", "docs/../outside.pdf", "docs\\01.pdf",
                                    "docs//01.pdf", "docs/./01.pdf", "config.json"])
def test_index_rejects_traversal_and_unapproved_files(package, unsafe):
    root, reservation = package
    data = json.loads((root / "final_manifest.json").read_text())
    data["cases"][0]["files"][unsafe] = "a" * 64
    write_json(root / "final_manifest.json", data)
    with pytest.raises(final.FinalGuardError):
        module.load_final_manifest(reservation)


@pytest.mark.parametrize("target", ["docs/01.pdf", "ground_truth.json", "docs", "case", "root", ".opened"])
def test_symlink_rejected_without_following(package, tmp_path, target):
    root, reservation = package
    if target == "root":
        alias = tmp_path / "linked-root"
        alias.symlink_to(root, target_is_directory=True)
        reservation = replace(reservation, directory=alias, marker=alias / ".opened")
    else:
        path = root / ".opened" if target == ".opened" else root / CASE if target == "case" else root / CASE / target
        backup = tmp_path / "outside-source"
        path.rename(backup)
        path.symlink_to(backup, target_is_directory=backup.is_dir())
    with pytest.raises(final.FinalGuardError):
        module.load_final_case(reservation, CASE)


def test_hardlinks_and_unregistered_extra_case_rejected(package, tmp_path):
    root, reservation = package
    os.link(root / CASE / "docs/01.pdf", tmp_path / "hardlink.pdf")
    with pytest.raises(final.FinalGuardError, match="未链接"):
        module.load_final_case(reservation, CASE)
    (tmp_path / "hardlink.pdf").unlink()
    (root / "unlisted-case").mkdir()
    with pytest.raises(final.FinalGuardError, match="未登记"):
        module.load_final_manifest(reservation)


@pytest.mark.parametrize("mutation", ["duplicate_case", "revision", "split", "synthetic", "numeric_true", "bad_hash"])
def test_index_structure_is_fixed(package, mutation):
    root, reservation = package
    path = root / "final_manifest.json"
    data = json.loads(path.read_text())
    if mutation == "duplicate_case":
        data["cases"].append(data["cases"][0])
    elif mutation == "bad_hash":
        data["cases"][0]["files"]["manifest.json"] = "z" * 64
    elif mutation == "numeric_true":
        data["synthetic"] = 1
    else:
        data[mutation] = False if mutation == "synthetic" else "changed"
    write_json(path, data)
    with pytest.raises(final.FinalGuardError):
        module.load_final_manifest(reservation)


def test_resource_limits_checked_before_reading_large_body(package, monkeypatch):
    _, reservation = package
    monkeypatch.setattr(module, "MAX_PDF_BYTES", 10)
    with pytest.raises(final.FinalGuardError) as caught:
        module.load_final_case(reservation, CASE)
    assert caught.value.code == "artifact_limit"


def test_missing_context_never_uses_facts_truth_registry(package):
    root, reservation = package
    (root / CASE / "evaluation_context.json").unlink()
    reindex(root)
    artifacts = module.load_final_case(reservation, CASE)
    assert artifacts["evaluation_context"] is None
    assert artifacts["facts"]["invoice_registry"]


def test_unknown_case_cannot_be_loaded_from_arbitrary_path(package):
    _, reservation = package
    with pytest.raises(final.FinalGuardError) as caught:
        module.load_final_case(reservation, "../outside")
    assert caught.value.code == "unknown_case"


def test_view_rejects_sealed_destination_and_output_symlink(package, tmp_path):
    root, reservation = package
    with pytest.raises(final.FinalGuardError):
        module.prepare_review_inputs(reservation, CASE, root / "host")
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "output-link"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(final.FinalGuardError):
        module.prepare_review_inputs(reservation, CASE, link)
    assert list(target.iterdir()) == []
