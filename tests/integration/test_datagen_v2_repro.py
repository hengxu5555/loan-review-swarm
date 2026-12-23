import json
from pathlib import Path
from random import Random

import pdfplumber
import pytest

from datagen.build import build
from datagen.render_v2 import WATERMARK, render_document
from datagen.templates import make_documents
from datagen.verify import hashes, verify
from loanreview.schemas import CaseFacts
from loanreview.schemas.evaluation import GroundTruthV2


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    root = tmp_path_factory.mktemp("v2-generated")
    first, second = root / "one", root / "two"
    selected = ("dev-001", "dev-002", "dev-003", "dev-004", "evolution-001", "evolution-005")
    build(first, only=selected)
    build(second, only=selected)
    return first, second


def test_identical_commands_produce_identical_bytes(generated):
    assert hashes(generated[0]) == hashes(generated[1])


def test_scans_logs_truth_and_traps_are_real(generated):
    report = verify(generated[0])
    assert report["cases"] == 6 and report["all_six_traps"]
    assert 0.15 <= report["scan_fraction"] <= 0.25
    assert report["digital_log_entries_checked"] > 100
    for root in generated[0].glob("*/*"):
        facts = CaseFacts.model_validate_json((root / "facts_truth.json").read_text())
        truth = GroundTruthV2.model_validate_json((root / "ground_truth.json").read_text())
        assert facts.review_date == truth.review_date
        assert len(truth.expected_findings) == 20 and truth.expected_conditions
        if root.name == "dev-004":
            manifest = json.loads((root / "manifest.json").read_text())
            assert all(f["pages"] == 12 for f in manifest["files"] if f["doc_type"] == "loan_contract")
        if root.name == "dev-001":
            manifest = json.loads((root / "manifest.json").read_text())
            appended = [a for f in manifest["files"] for a in f["appended_docs"]]
            assert len(appended) == 1 and appended[0]["page_end"] - appended[0]["page_start"] == 1


def test_eleven_types_have_two_readable_materially_different_layouts(tmp_path: Path):
    docs = make_documents("layout-test", "liquidity_entrusted_guarantee", Random(123))
    mortgage = next(
        d
        for d in make_documents("layout-test", "liquidity_entrusted_mortgage", Random(123))
        if d["doc_type"] == "mortgage_contract"
    )
    docs.append(mortgage)
    for index, doc in enumerate(docs):
        doc["doc_id"] = f"layout-test:{index}"
        paths = []
        for layout in ("a", "b"):
            path = tmp_path / f"{index}-{layout}.pdf"
            _, log = render_document(path, doc, "layout-test", layout)
            with pdfplumber.open(path) as pdf:
                text = "\n".join(page.extract_text() or "" for page in pdf.pages)
                assert all(WATERMARK in (page.extract_text() or "") for page in pdf.pages)
                for value in doc["fields"].values():
                    expected = "是" if value is True else "否" if value is False else str(value)
                    assert expected.replace(" ", "") in text.replace(" ", "").replace("\n", "")
            assert {key for key in log if not key.startswith("seals.")} == set(doc["fields"])
            paths.append(path)
        assert paths[0].read_bytes() != paths[1].read_bytes()
