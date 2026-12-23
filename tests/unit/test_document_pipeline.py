from __future__ import annotations

import json
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from datagen.generate import generate
from evals.runner import reserve_test_run, score_extraction
from loanreview.extraction.normalizers import cn_amount_to_decimal, normalize_date, normalize_org_name
from loanreview.ingest.loader import load_case_bundle
from loanreview.parsing.coords import from_bottom_left, rotate_bbox
from loanreview.parsing.pdf_text import parse_pdf
from loanreview.schemas.common import BBox


@pytest.fixture()
def synthetic_case(tmp_path: Path) -> Path:
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    (scenarios / "dev.yaml").write_text(json.dumps({"seed": 20261115, "cases": [{"id": "dev-001", "defects": []}]}))
    generate(scenarios, tmp_path / "data", ("dev",))
    return tmp_path / "data" / "dev" / "dev-001"


def test_actual_pdf_fields_evidence_and_no_truth_backfeed(
    synthetic_case: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = Path.read_text
    forbidden = {"manifest.json", "facts_truth.json", "ground_truth.json", "evaluation_context.json"}

    def guarded(path: Path, *args: object, **kwargs: object) -> str:
        assert path.name not in forbidden, "runtime must never read evaluation answers"
        return original(path, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(Path, "read_text", guarded)
        bundle = load_case_bundle(synthetic_case)
    assert len(bundle.documents) == 11
    assert bundle.facts.drawdown.amount.value == Decimal("600000.00")
    assert bundle.facts.loan_contracts[1].key_clauses["第二条"].evidence.bbox is not None
    assert bundle.facts.loan_contracts[1].seals.borrower_seal.value is None
    assert bundle.facts.invoice_registry == []
    assert all(
        field.evidence and field.evidence.page >= 1 and field.evidence.bbox
        for values in bundle.fields.values()
        for field in values
    )
    classification, extraction = score_extraction(bundle, synthetic_case)
    assert classification["correct"] == classification["total"]
    assert extraction["correct"] == extraction["total"]


def test_generation_and_cached_extraction_are_reproducible(synthetic_case: Path) -> None:
    before = {path.name: sha256(path.read_bytes()).hexdigest() for path in (synthetic_case / "docs").glob("*.pdf")}
    scenarios = synthetic_case.parents[2] / "scenarios"
    generate(scenarios, synthetic_case.parents[1], ("dev",))
    after = {path.name: sha256(path.read_bytes()).hexdigest() for path in (synthetic_case / "docs").glob("*.pdf")}
    assert before == after
    first = load_case_bundle(synthetic_case)
    second = load_case_bundle(synthetic_case)
    assert first.facts == second.facts
    assert first.fields == second.fields


def test_scanned_page_is_not_fabricated_text(tmp_path: Path) -> None:
    path = tmp_path / "scan.pdf"
    Image.new("RGB", (300, 400), "white").save(path, "PDF")
    parsed = parse_pdf(path, "scan")
    assert parsed.blocks == [] and parsed.scan_pages == [1]


def test_test_lock_is_mode_specific_and_never_reopened(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="reserved"):
        reserve_test_run(tmp_path, "pipeline", False)
    reserve_test_run(tmp_path, "pipeline", True)
    reserve_test_run(tmp_path, "swarm", True)
    with pytest.raises(FileExistsError):
        reserve_test_run(tmp_path, "pipeline", True)


def test_coordinates() -> None:
    box = from_bottom_left(10, 20, 50, 70, 100)
    assert box == BBox(x0=10, y0=30, x1=50, y1=80)
    assert rotate_bbox(rotate_bbox(box, 80, 100, 90), 100, 80, 270) == box
    with pytest.raises(ValueError):
        rotate_bbox(box, 80, 100, 45)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("壹拾万元整", "100000.00"),
        ("壹佰贰拾叁万肆仟伍佰陆拾柒元捌角玖分", "1234567.89"),
        ("零元伍分", "0.05"),
        ("人民币 1,234.50 元", "1234.50"),
    ],
)
def test_chinese_amounts(raw: str, expected: str) -> None:
    assert cn_amount_to_decimal(raw) == Decimal(expected)


@given(st.decimals(min_value=0, max_value=100000000, places=2, allow_nan=False, allow_infinity=False))
def test_decimal_amount_roundtrip(value: Decimal) -> None:
    assert cn_amount_to_decimal(f"人民币{value:,.2f}元") == value


def test_normalization_is_exact() -> None:
    assert normalize_org_name(" 模拟 公司（上海） ") == "模拟公司(上海)"
    assert normalize_org_name("星河有限公司") != normalize_org_name("星何有限公司")
    assert normalize_date("2026年9月10日").isoformat() == "2026-09-10"
    with pytest.raises(ValueError):
        cn_amount_to_decimal("")


def test_image_pdf_ingestion_requires_human(tmp_path: Path) -> None:
    from loanreview.review.engine import evaluate_facts

    root = tmp_path / "scanned-case"
    (root / "docs").mkdir(parents=True)
    (root / "case.json").write_text(json.dumps({"review_date": "2026-09-10"}))
    Image.new("RGB", (300, 400), "white").save(root / "docs" / "credit_approval.pdf", "PDF")
    bundle = load_case_bundle(root)
    assert bundle.documents[0].source == "scanned"
    assert bundle.warnings and "OCR" in bundle.warnings[0]
    assert all(not values for values in bundle.fields.values())
    findings = evaluate_facts(bundle.facts)
    assert not any(f.check_id == "C-APR-001" and f.status == "pass" for f in findings)


@given(st.decimals(min_value=0, max_value=999999999999, places=2, allow_nan=False, allow_infinity=False))
def test_chinese_uppercase_roundtrip(value: Decimal) -> None:
    from datagen.amounts import uppercase_money

    assert cn_amount_to_decimal(uppercase_money(str(value))) == value


def test_invalid_amount_does_not_become_a_financial_fact() -> None:
    for raw in ("NaN", "Infinity", "不详"):
        with pytest.raises(ValueError):
            cn_amount_to_decimal(raw)
