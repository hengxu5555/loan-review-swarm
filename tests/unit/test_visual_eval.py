from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from datagen.generate import generate
from evals.visual import declared_truth, run_visual, score_visibility
from loanreview.ingest.loader import ParsedCase
from loanreview.schemas.common import BBox, DocType, Evidence
from loanreview.schemas.document import Document, ExtractedField
from loanreview.schemas.facts import CaseFacts


def test_unknown_truth_and_unknown_detection_have_different_denominators() -> None:
    document = Document(
        doc_id="fixture",
        case_id="case",
        doc_type=DocType.LOAN_CONTRACT,
        file_name="signed.pdf",
        sha256="1" * 64,
        pages=1,
        version_label="signed",
    )
    bundle = ParsedCase(
        facts=CaseFacts(case_id="case", review_date=date(2026, 9, 10), documents=[document]),
        documents=[document],
        blocks={},
        fields={
            "fixture": [
                ExtractedField(
                    doc_id="fixture",
                    field_key="seals.borrower_seal",
                    value=True,
                    value_type="bool",
                    extractor="vision",
                    evidence=Evidence(
                        doc_id="fixture", page=1, bbox=BBox(x0=10, y0=10, x1=90, y1=90), text="visible fixture mark"
                    ),
                )
            ]
        },
        warnings=[],
    )
    score = score_visibility(
        bundle,
        {
            "signed.pdf": {
                "seals.borrower_seal": False,
                "seals.counterparty_seal": True,
                "seals.legal_rep_signature": None,
            }
        },
    )
    assert score["regions"] == 3 and score["truth_known"] == 2 and score["truth_unknown"] == 1
    assert score["measured"] == 1 and score["unknown"] == 1 and score["correct"] == 0
    assert score["false_visible_missing"] == 1
    missing_annotations = score_visibility(bundle, {})
    assert missing_annotations["truth_unknown"] == 3 and missing_annotations["false_visible_missing"] == 0


def test_explicit_unknown_visual_truth_is_never_filled_from_template(tmp_path: Path) -> None:
    (tmp_path / "visual_truth.json").write_text(
        json.dumps({"documents": {"signed.pdf": {"seals.borrower_seal": None}}})
    )
    truth, source = declared_truth(tmp_path, tmp_path / "does-not-exist.yaml")
    assert truth["signed.pdf"]["seals.borrower_seal"] is None and source == "explicit visual_truth.json"


def test_synthetic_visual_report_is_separate_and_uses_actual_pixels(tmp_path: Path) -> None:
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    plan = scenarios / "dev.yaml"
    plan.write_text(json.dumps({"seed": 20, "cases": [{"id": "dev-visual", "defects": ["seal_missing"]}]}))
    generate(scenarios, tmp_path / "data", ("dev",))
    target, report = run_visual(tmp_path / "data", tmp_path / "reports", plan)
    assert report["mode"] == "pipeline" and report["profile"] == "synthetic_visual"
    assert report["summary"]["visual_measured"] == 9 and report["summary"]["visual_correct"] == 9
    assert report["summary"]["visual_expected_missing"] == 1
    assert report["summary"]["visual_unknown"] == report["summary"]["visual_false_visible_missing"] == 0
    assert report["summary"]["blocker_false_releases"] == 0
    assert report["summary"]["verdict_accuracy"] == 1
    assert target.name.endswith("synthetic_visual.json") and target.with_suffix(".md").is_file()
    assert all(Path(path).is_file() for path in report["cases"][0]["visual"]["page_images"].values())
