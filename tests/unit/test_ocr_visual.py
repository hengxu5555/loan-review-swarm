from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from datagen.generate import generate
from loanreview.extraction.normalizers import normalize_date
from loanreview.extraction.seals import (
    PageImage,
    SealDetectionConfig,
    SealRegion,
    detect_seals,
    synthetic_demo_seal_config,
)
from loanreview.ingest.loader import load_case_bundle
from loanreview.parsing.limits import MaterialLimits
from loanreview.parsing.ocr import OCRUnavailable, TesseractOCR, parse_tsv
from loanreview.parsing.render import render_page
from loanreview.schemas.common import BBox, DocType
from loanreview.schemas.document import Document, TextBlock


def _doc(pages: int = 1) -> Document:
    return Document(
        doc_id="test:doc",
        case_id="test",
        doc_type=DocType.LOAN_CONTRACT,
        file_name="contract.pdf",
        sha256="0" * 64,
        pages=pages,
    )


def test_tesseract_tsv_coordinates_and_confidence() -> None:
    tsv = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    tsv += "5\t1\t1\t1\t1\t1\t100\t200\t300\t40\t87.5\tINVOICE\n"
    tsv += "5\t1\t1\t1\t1\t2\t420\t200\t200\t40\t95\t600000.00\n"
    blocks = parse_tsv(tsv, "doc", 3, (1000, 2000), (500, 1000))
    assert blocks[0].page == 3 and blocks[0].source == "ocr"
    assert blocks[0].bbox == BBox(x0=50, y0=100, x1=310, y1=120)
    assert blocks[0].confidence == 0.875
    with pytest.raises(OCRUnavailable, match="coordinates"):
        parse_tsv(tsv.replace("\t100\t200\t300", "\t900\t200\t300"), "doc", 1, (1000, 2000), (500, 1000))


def test_ocr_date_spacing_never_joins_broken_digits() -> None:
    assert normalize_date("2026 年 09 月 10 日") == date(2026, 9, 10)
    with pytest.raises(ValueError):
        normalize_date("202 6年09月10日")


def test_malformed_tsv_fails_safely() -> None:
    with pytest.raises(OCRUnavailable, match="malformed TSV"):
        parse_tsv("level\ttext\n5\n", "doc", 1, (200, 200), (200, 200))
    with pytest.raises(OCRUnavailable, match="malformed TSV"):
        parse_tsv("level\ttext\n5\t" + "a" * 200000, "doc", 1, (200, 200), (200, 200))


@pytest.mark.parametrize("kind", ["duplicate", "empty_region", "large_text"])
def test_invalid_ocr_adapter_evidence_is_discarded(tmp_path: Path, kind: str) -> None:
    root = tmp_path / "case"
    (root / "docs").mkdir(parents=True)
    (root / "case.json").write_text(json.dumps({"review_date": "2026-09-10"}))
    Image.new("RGB", (300, 300), "white").save(root / "docs" / "invoice.png")

    class InvalidFixtureOCR:
        fingerprint = "test-only-invalid"

        def recognize(
            self, image_path: Path, doc_id: str, page: int, page_size_pt: tuple[float, float]
        ) -> list[TextBlock]:
            block = TextBlock(
                doc_id=doc_id,
                page=page,
                block_id=f"{doc_id}:ocr:1",
                source="ocr",
                text="价税合计：100.00",
                bbox=BBox(x0=10, y0=10, x1=10 if kind == "empty_region" else 100, y1=30),
            )
            return [block, block] if kind == "duplicate" else [block]

    result = load_case_bundle(
        root,
        ocr_adapter=InvalidFixtureOCR(),
        limits=MaterialLimits(max_page_chars=10 if kind == "large_text" else 200000),
    )
    assert result.warnings and result.facts.invoices[0].total_with_tax.value is None
    assert not result.blocks[result.documents[0].doc_id]


def test_real_local_english_ocr_when_available(tmp_path: Path) -> None:
    if shutil.which("tesseract") is None:
        pytest.skip("optional local Tesseract binary is not installed")
    adapter = TesseractOCR(language="eng")
    if "eng" not in adapter.available_languages():
        pytest.skip("local English OCR language data is not installed")
    path = tmp_path / "english.png"
    image = Image.new("RGB", (1000, 180), "white")
    ImageDraw.Draw(image).text((30, 45), "INVOICE 600000.00", fill="black", font=ImageFont.load_default(size=55))
    image.save(path)
    blocks = adapter.recognize(path, "english", 1, (500, 90))
    assert "600000.00" in " ".join(block.text for block in blocks)
    assert all(block.source == "ocr" and 0 <= block.confidence <= 1 and block.bbox.x1 <= 500 for block in blocks)


def test_ocr_missing_language_and_timeout_are_explicit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "blank.png"
    Image.new("RGB", (200, 100), "white").save(path)
    monkeypatch.setattr(TesseractOCR, "available_languages", lambda self: {"eng"})
    with pytest.raises(OCRUnavailable, match="chi_sim"):
        TesseractOCR(language="chi_sim+eng").recognize(path, "doc", 1, (200, 100))

    def timed_out(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired("tesseract", 1)

    monkeypatch.setattr("loanreview.parsing.ocr.subprocess.run", timed_out)
    with pytest.raises(OCRUnavailable, match="timed out"):
        TesseractOCR(language="eng", executable=shutil.which("tesseract") or "/bin/true").recognize(
            path, "doc", 1, (200, 100)
        )


def test_real_local_chinese_scanned_pdf_when_available(tmp_path: Path) -> None:
    tessdata = Path(__file__).resolve().parents[2] / "var" / "tessdata"
    if shutil.which("tesseract") is None or not (tessdata / "chi_sim.traineddata").is_file():
        pytest.skip("optional, explicitly installed local Chinese Tesseract model is not present")
    adapter = TesseractOCR(language="chi_sim", tessdata_dir=str(tessdata))
    assert "chi_sim" in adapter.available_languages()
    root = tmp_path / "case"
    (root / "docs").mkdir(parents=True)
    (root / "case.json").write_text(json.dumps({"review_date": "2026-09-10"}))
    source = tmp_path / "original.pdf"
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    canvas = Canvas(str(source), pagesize=(595.2756, 841.8898), invariant=1)
    canvas.setFont("STSong-Light", 22)
    for index, text in enumerate(
        [
            "模拟材料 仅供本地识别验证",
            "发票",
            "发票号码：001234567890",
            "开票日期：2026年09月10日",
            "价税合计：600000.00",
            "购买方名称：模拟借款有限公司",
        ]
    ):
        canvas.drawString(35, 785 - index * 60, text)
    canvas.save()
    image_path = render_page(source, 1, scale=3, cache_dir=tmp_path / "pages")
    with Image.open(image_path) as image:
        image.convert("RGB").save(root / "docs" / "invoice-scan.pdf", "PDF", resolution=216)
    before = load_case_bundle(root)
    assert before.documents[0].source == "scanned" and not before.blocks[before.documents[0].doc_id]
    bundle = load_case_bundle(root, ocr_adapter=adapter)
    invoice = bundle.facts.invoices[0]
    assert not bundle.warnings and invoice.total_with_tax.value == Decimal("600000.00")
    assert invoice.invoice_no.value == "001234567890" and invoice.invoice_date.value == date(2026, 9, 10)
    assert invoice.buyer_name.value == "模拟借款有限公司"
    for fact in [invoice.total_with_tax, invoice.invoice_no, invoice.invoice_date, invoice.buyer_name]:
        assert 0 < fact.confidence <= 0.99
        assert fact.evidence.page == 1 and fact.evidence.bbox.x1 < 596 and fact.evidence.bbox.y1 < 843
        matching = next(
            block for block in bundle.blocks[bundle.documents[0].doc_id] if block.text == fact.evidence.text
        )
        assert fact.evidence.bbox == matching.bbox and fact.confidence <= matching.confidence


def test_ocr_loader_propagates_uncertainty_and_invalidates_text_cache(tmp_path: Path) -> None:
    root = tmp_path / "case"
    (root / "docs").mkdir(parents=True)
    (root / "case.json").write_text(json.dumps({"review_date": "2026-09-10"}))
    Image.new("RGB", (600, 800), "white").save(root / "docs" / "invoice.pdf", "PDF")

    class LocalFixtureOCR:
        fingerprint = "test-only"
        value = "600000.00"

        def recognize(
            self, image_path: Path, doc_id: str, page: int, page_size_pt: tuple[float, float]
        ) -> list[TextBlock]:
            assert image_path.is_file()
            return [
                TextBlock(
                    doc_id=doc_id,
                    page=page,
                    block_id=f"{doc_id}:ocr:1",
                    source="ocr",
                    confidence=0.61,
                    text="价税合计：" + self.value,
                    bbox=BBox(x0=10, y0=10, x1=300, y1=30),
                )
            ]

    before = load_case_bundle(root)
    assert before.facts.invoices[0].total_with_tax.value is None
    adapter = LocalFixtureOCR()
    first = load_case_bundle(root, ocr_adapter=adapter)
    assert first.facts.invoices[0].total_with_tax.value == Decimal("600000.00")
    assert first.facts.invoices[0].total_with_tax.confidence == 0.61
    adapter.value = "500000.00"
    second = load_case_bundle(root, ocr_adapter=adapter)
    assert second.facts.invoices[0].total_with_tax.value == Decimal("500000.00")
    assert first.documents[0].source == second.documents[0].source == "scanned"


def _region_image(tmp_path: Path, name: str, drawing: str) -> Path:
    path = tmp_path / f"{name}.png"
    image = Image.new("RGB", (160, 160), "white")
    draw = ImageDraw.Draw(image)
    if drawing == "circle":
        draw.ellipse((25, 25, 135, 135), outline=(190, 30, 30), width=4)
    elif drawing == "text":
        draw.text((20, 65), "APPROVED", fill=(190, 30, 30), font=ImageFont.load_default(size=20))
    elif drawing == "dark":
        draw.rectangle((0, 0, 159, 159), fill=(70, 70, 70))
    image.save(path)
    return path


@pytest.mark.parametrize(("drawing", "expected"), [("circle", True), ("blank", False), ("text", None), ("dark", None)])
def test_seal_visible_presence_not_authenticity(tmp_path: Path, drawing: str, expected: bool | None) -> None:
    image = _region_image(tmp_path, drawing, drawing)
    config = SealDetectionConfig(
        "fixture", {DocType.LOAN_CONTRACT: (SealRegion("borrower_seal", "last", (0, 0, 1, 1)),)}, layout_confirmed=True
    )
    result = detect_seals(_doc(pages=2), {2: PageImage(image, (80, 80))}, config)
    assert result[0].value is expected and result[0].extractor == "vision"
    assert result[0].evidence.page == 2 and result[0].evidence.bbox == BBox(x0=0, y0=0, x1=80, y1=80)
    assert "不验证真伪" in result[0].evidence.text
    assert detect_seals(_doc(), {1: PageImage(image, (80, 80))}, None) == []
    assert detect_seals(_doc(), {}, config) == []


def test_demo_presence_uses_real_pdf_pixels_and_preserves_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    (scenarios / "dev.yaml").write_text(
        json.dumps({"seed": 10, "cases": [{"id": "dev-visual", "defects": ["seal_missing"]}]})
    )
    generate(scenarios, tmp_path / "data", ("dev",))
    root = tmp_path / "data" / "dev" / "dev-visual"
    original = Path.read_text

    def guard(path: Path, *args: object, **kwargs: object) -> str:
        assert path.name not in {"ground_truth.json", "facts_truth.json", "manifest.json"}
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", guard)
    baseline = load_case_bundle(root)
    assert baseline.facts.signed_loan_contract().seals.borrower_seal.value is None
    detected = load_case_bundle(root, seal_config=synthetic_demo_seal_config())
    seals = detected.facts.signed_loan_contract().seals
    assert seals.borrower_seal.value is False
    assert seals.counterparty_seal.value is True and seals.legal_rep_signature.value is True
    assert seals.borrower_seal.evidence.bbox is not None


def test_multiple_details_and_conditions_keep_page_evidence(tmp_path: Path) -> None:
    root = tmp_path / "case"
    (root / "docs").mkdir(parents=True)
    (root / "case.json").write_text(json.dumps({"review_date": "2026-09-10"}))
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    documents = {
        "invoice.pdf": [
            ["发票", "品名一：钢材", "品名一含税金额：100.00"],
            ["品名二：五金", "品名二含税金额：200.00", "品名3：工具", "品名3含税金额：300.00"],
        ],
        "credit_approval.pdf": [
            ["授信批复", "放款前提条件：放款前提供股东会决议"],
            ["放款前提条件：取得额外保证", "放款前提条件三：核对其他事项"],
        ],
        "loan_contract-signed.pdf": [["借款合同", "第一条约定：利率约定"], ["第三条约定：违约责任约定"]],
    }
    for name, pages in documents.items():
        canvas = Canvas(str(root / "docs" / name), pagesize=(500, 700), invariant=1)
        for lines in pages:
            canvas.setFont("STSong-Light", 12)
            for index, text in enumerate(lines):
                canvas.drawString(30, 650 - index * 30, text)
            canvas.showPage()
        canvas.save()
    bundle = load_case_bundle(root)
    assert [item.name.value for item in bundle.facts.invoices[0].items] == ["钢材", "五金", "工具"]
    assert bundle.facts.invoices[0].items[1].amount_with_tax.evidence.page == 2
    assert len(bundle.facts.approval.conditions_text) == 3
    assert bundle.facts.approval.conditions_text[1].evidence.page == 2
    assert bundle.facts.loan_contracts[0].key_clauses["第三条"].evidence.page == 2


def test_unconfirmed_or_low_resolution_region_remains_unknown(tmp_path: Path) -> None:
    path = tmp_path / "tiny.png"
    Image.new("RGB", (20, 20), "white").save(path)
    regions = {DocType.LOAN_CONTRACT: (SealRegion("borrower_seal", 1, (0, 0, 1, 1)),)}
    assert detect_seals(_doc(), {1: PageImage(path, (80, 80))}, SealDetectionConfig("unconfirmed", regions)) == []
    fields = detect_seals(
        _doc(), {1: PageImage(path, (80, 80))}, SealDetectionConfig("confirmed", regions, layout_confirmed=True)
    )
    assert fields[0].value is None and fields[0].confidence == 0
