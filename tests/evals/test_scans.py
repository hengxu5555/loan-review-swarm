"""Fixed scanned-page denominator; generated labels are never OCR predictions."""

from pathlib import Path

import pytest

from evals.scans import evaluate_scans, scan_inventory, score_transcription


def test_public_scan_inventory_and_not_run_never_load_model(tmp_path, monkeypatch):
    import evals.scans as module

    pages = scan_inventory(Path("data/v2"))
    assert len(pages) == 57
    assert len({(p["case_id"], p["file"], p["page"]) for p in pages}) == 57
    monkeypatch.setattr(module, "_transcribe", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called model")))
    _, report = evaluate_scans(out_dir=tmp_path)
    assert report["execution"] == "not_run"
    assert report["summary"]["pages_total"] == 57
    assert report["summary"]["pages_successful"] is None
    assert report["summary"]["field_acceptance_rate"] is None
    assert all(row["status"] == "not_run" for row in report["pages"])


def test_no_transcription_is_unknown_not_zero_success():
    assert score_transcription(None, ["可见原文"]) == {"line_hits": None, "expected_lines": 1, "line_recall": None}
    assert score_transcription(["可见原文"], ["可见 原文"])["line_recall"] == 1
    assert score_transcription(["原文"], ["其他"])["line_recall"] == 0


def test_scanned_field_acceptance_uses_actual_receipts_not_labels():
    import json

    from evals.graders.extraction import submission_acceptance

    manifest = {"files": [{"file": "a.pdf", "pages": 2, "scanned_pages": [2]}]}
    state = {
        "documents": [{"doc_id": "d", "file_name": "a.pdf"}],
        "field_submissions": [
            {"doc_id": "d", "accepted": True, "input_json": json.dumps({"refs": ["D1:L1.1"]})},
            {"doc_id": "d", "accepted": False, "input_json": json.dumps({"refs": ["D1:L2.1"]})},
            {"doc_id": "d", "accepted": True, "input_json": json.dumps({"refs": ["D1:L2.2"]})},
            {"doc_id": "d", "accepted": False, "input_json": json.dumps({"refs": []})},
        ],
    }
    result = submission_acceptance(state, manifest)
    assert result["scanned_field_acceptance_rate"]["value"] == 0.5
    assert result["scanned_field_acceptance_rate"]["denominator"] == 2
    assert result["unlocated_field_submissions"]["value"] == 1
    assert submission_acceptance(None, manifest)["scanned_field_acceptance_rate"]["value"] is None


@pytest.mark.parametrize("verified", [True, False])
def test_real_document_path_uses_ledger_and_stops_after_unverified_usage(tmp_path, monkeypatch, verified):
    from evals.scans import _transcribe
    from loanreview.harness.settings import ModelAlias, Settings
    from loanreview.llm.structured import Usage
    from loanreview.parsing.vlm import VLMOCR
    from loanreview.schemas.common import BBox
    from loanreview.schemas.document import TextBlock

    called = []

    def offline(self, image_path, doc_id, page, page_size_pt):
        called.append((doc_id, page))
        self.usage_sink(Usage(10, 5, attempts=1, verified=verified))
        return [
            TextBlock(
                doc_id=doc_id,
                page=page,
                block_id="offline-transcription",
                text="synthetic OCR fixture",
                source="ocr",
                bbox=BBox(x0=1, y0=1, x1=100, y1=20),
                confidence=0.99,
            )
        ]

    monkeypatch.setattr(VLMOCR, "recognize", offline)
    alias = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="offline-fixture", model="offline")
    settings = Settings(
        _env_file=None,
        LR_MODEL_MAIN=alias,
        LR_MODEL_READER=alias,
        LR_MODEL_VLM=alias,
        LR_TOOL_MODELS_ENABLED=True,
        OCR_BACKEND="vlm",
    )
    rows = _transcribe(Path("data/v2"), scan_inventory(Path("data/v2"))[:2], tmp_path, settings)
    assert len(rows) == 2
    assert len(called) == (2 if verified else 1)
    assert rows[0]["tokens_in"] == 10 and rows[0]["tokens_out"] == 5
    assert rows[0]["status"] == ("transcribed" if verified else "unknown")
    assert rows[1]["status"] == ("transcribed" if verified else "not_run")
    if not verified:
        assert rows[1]["tokens_in"] is None  # Do not double count earlier failed costs.


def test_invalid_submission_is_rejected_receipt_not_grader_crash():
    from evals.graders.extraction import submission_acceptance

    state = {
        "documents": [{"doc_id": "d", "file_name": "scan.pdf"}],
        "field_submissions": [{"doc_id": "d", "accepted": False, "input_json": '["malformed", "field"]'}],
    }
    metrics = submission_acceptance(state, {"files": [{"file": "scan.pdf", "pages": 1, "scanned_pages": [1]}]})
    assert metrics["scanned_field_acceptance_rate"]["value"] == 0
    assert metrics["scanned_field_acceptance_rate"]["denominator"] == 1
