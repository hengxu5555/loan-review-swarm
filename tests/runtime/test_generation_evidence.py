import hashlib
import json
from pathlib import Path

import pytest
from reportlab.pdfgen.canvas import Canvas

from scripts.check_generation import verify


def corpus(tmp_path: Path):
    root = tmp_path / "data/v2"
    case = root / "dev/dev-001"
    (case / "docs").mkdir(parents=True)
    (root / "evolution").mkdir()
    pdf = case / "docs/01.pdf"
    canvas = Canvas(str(pdf))
    canvas.drawString(20, 20, "SYNTHETIC")
    canvas.save()
    manifest = {
        "schema": "synthetic-manifest-v2", "synthetic": True, "case_id": "dev-001",
        "files": [{"file": "01.pdf", "sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
                   "pages": 1, "scanned_pages": [], "doc_type": "invoice", "layout": "a"}],
    }
    (case / "manifest.json").write_text(json.dumps(manifest))
    (case / "ground_truth.json").write_text("never open this answer fixture")
    hashes = tmp_path / "hashes.json"
    hashes.write_text(json.dumps({
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (pdf, case / "manifest.json")
    }))
    evidence = tmp_path / "generation.json"
    evidence.write_text(json.dumps({
        "cases": 1, "files": 1, "pages": 1, "scanned_pages": 0,
        "scan_fraction": 0, "layouts": {"invoice": ["a"]},
    }))
    return root, evidence, hashes


def test_generation_integrity_does_not_open_answers(tmp_path: Path, monkeypatch):
    root, evidence, hashes = corpus(tmp_path)
    original = Path.open

    def open_without_answers(path, *args, **kwargs):
        assert "truth" not in path.name
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_without_answers)
    result = verify(root, evidence, hashes)
    assert result["hashes_checked"] == 2 and result["answer_files_opened"] is False
    assert result["verification_kind"] == "manifest_and_pdf_integrity_not_model_evaluation"


@pytest.mark.parametrize("damage", ["pdf", "counts", "extra"])
def test_generation_integrity_rejects_stale_or_extra_material(tmp_path: Path, damage):
    root, evidence, hashes = corpus(tmp_path)
    if damage == "pdf":
        (root / "dev/dev-001/docs/01.pdf").write_bytes(b"modified")
    elif damage == "counts":
        report = json.loads(evidence.read_text())
        report["cases"] = 2
        evidence.write_text(json.dumps(report))
    else:
        (root / "dev/dev-001/docs/02.pdf").write_bytes(b"unexpected")
    with pytest.raises(ValueError):
        verify(root, evidence, hashes)
