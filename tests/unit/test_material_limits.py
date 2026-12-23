from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from loanreview.ingest.loader import load_case_bundle
from loanreview.parsing.limits import DEFAULT_LIMITS, MaterialError, validate_image
from loanreview.parsing.pdf_text import parse_pdf
from loanreview.parsing.render import render_page


def make_pdf(path: Path, *, pages: int = 1, encrypted: bool = False, outside_page: bool = False) -> None:
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    encryption = StandardEncryption("secret", ownerPassword="owner") if encrypted else None
    canvas = Canvas(str(path), pagesize=(400, 600), invariant=1, encrypt=encryption)
    for index in range(pages):
        canvas.setFont("STSong-Light", 12)
        canvas.drawString(40, 560, "借款合同" if index == 0 else "签订日期：2026-09-05")
        canvas.drawString(
            -20 if outside_page else 40, 520, "合同编号：MULTI-001" if index == 0 else "借款金额：100000.00"
        )
        canvas.showPage()
    canvas.save()


def make_case(tmp_path: Path) -> Path:
    root = tmp_path / "case"
    (root / "docs").mkdir(parents=True)
    (root / "case.json").write_text(json.dumps({"review_date": "2026-09-10"}))
    return root


def test_multipage_pdf_anchors_fields_on_actual_page(tmp_path: Path) -> None:
    root = make_case(tmp_path)
    make_pdf(root / "docs" / "loan_contract-signed.pdf", pages=2)
    bundle = load_case_bundle(root)
    document = bundle.documents[0]
    assert document.pages == 2
    contract = bundle.facts.signed_loan_contract()
    assert contract.contract_no.evidence.page == 1
    evidence = contract.signed_date.evidence
    assert evidence.page == 2
    assert evidence.text == "签订日期：2026-09-05"
    assert evidence.bbox.x0 == pytest.approx(40)
    assert 20 < evidence.bbox.y0 < evidence.bbox.y1 < 60
    assert all(
        0 <= block.bbox.x0 <= block.bbox.x1 <= 400 and 0 <= block.bbox.y0 <= block.bbox.y1 <= 600
        for block in bundle.blocks[document.doc_id]
    )


def test_pdf_page_cap_precedes_text_extraction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "long.pdf"
    make_pdf(path, pages=3)

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("oversized PDF reached the text parser")

    monkeypatch.setattr("loanreview.parsing.pdf_text.pdfplumber.open", forbidden)
    with pytest.raises(MaterialError, match="between 1 and 2 pages"):
        parse_pdf(path, "long", limits=replace(DEFAULT_LIMITS, max_pdf_pages=2))


def test_pdf_text_cap(tmp_path: Path) -> None:
    path = tmp_path / "dense.pdf"
    make_pdf(path)
    with pytest.raises(MaterialError, match="character limit"):
        parse_pdf(path, "dense", limits=replace(DEFAULT_LIMITS, max_page_chars=2))


def test_encrypted_and_corrupt_pdfs_are_input_errors(tmp_path: Path) -> None:
    protected = tmp_path / "encrypted.pdf"
    make_pdf(protected, encrypted=True)
    with pytest.raises(MaterialError, match="Encrypted"):
        parse_pdf(protected, "protected")
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.7\nnot a valid PDF")
    with pytest.raises(MaterialError, match="Damaged"):
        parse_pdf(broken, "broken")


def test_offpage_text_cannot_be_used_as_evidence(tmp_path: Path) -> None:
    path = tmp_path / "invisible.pdf"
    make_pdf(path, outside_page=True)
    with pytest.raises(MaterialError, match="outside the visible page"):
        parse_pdf(path, "offpage")


def test_image_pixel_limit_and_corruption(tmp_path: Path) -> None:
    large = tmp_path / "large.png"
    Image.new("RGB", (11, 11), "white").save(large)
    with pytest.raises(MaterialError, match="pixels"):
        validate_image(large, replace(DEFAULT_LIMITS, max_image_pixels=100))
    invalid = tmp_path / "renamed.jpg"
    invalid.write_text("this is not an image")
    with pytest.raises(MaterialError, match="image"):
        validate_image(invalid)
    with pytest.raises(MaterialError, match="file size"):
        validate_image(large, replace(DEFAULT_LIMITS, max_file_bytes=1))


def test_package_and_metadata_limits(tmp_path: Path) -> None:
    root = make_case(tmp_path)
    make_pdf(root / "docs" / "loan_contract.pdf", pages=2)
    with pytest.raises(MaterialError, match="total pages"):
        load_case_bundle(root, limits=replace(DEFAULT_LIMITS, max_case_pages=1))
    with pytest.raises(MaterialError, match="byte limit"):
        load_case_bundle(root, limits=replace(DEFAULT_LIMITS, max_case_bytes=1))
    with pytest.raises(MaterialError, match="file size"):
        load_case_bundle(root, limits=replace(DEFAULT_LIMITS, max_metadata_bytes=1))
    make_pdf(root / "docs" / "second.pdf")
    with pytest.raises(MaterialError, match="document count"):
        load_case_bundle(root, limits=replace(DEFAULT_LIMITS, max_documents=1))


def test_symlink_materials_are_rejected(tmp_path: Path) -> None:
    root = make_case(tmp_path)
    original = tmp_path / "source.pdf"
    make_pdf(original)
    (root / "docs" / "link.pdf").symlink_to(original)
    with pytest.raises(MaterialError, match="symlinks"):
        load_case_bundle(root)


def test_rendering_enforces_scale_and_pixel_caps(tmp_path: Path) -> None:
    path = tmp_path / "page.pdf"
    make_pdf(path)
    for scale in (0, -1, float("inf"), float("nan"), 100):
        with pytest.raises(MaterialError, match="scale"):
            render_page(path, 1, tmp_path / "cache", scale=scale)
    with pytest.raises(MaterialError, match="pixel limit"):
        render_page(path, 1, tmp_path / "cache", limits=replace(DEFAULT_LIMITS, max_render_pixels=100))
    with pytest.raises(MaterialError, match="page out of range"):
        render_page(path, 2, tmp_path / "cache")
    assert not (tmp_path / "cache").exists()


def test_pdf_embedded_image_dimensions_are_checked_before_render(tmp_path: Path) -> None:
    path = tmp_path / "image-page.pdf"
    Image.new("RGB", (11, 11), "white").save(path, "PDF")
    with pytest.raises(MaterialError, match="Embedded PDF image"):
        parse_pdf(path, "embedded", limits=replace(DEFAULT_LIMITS, max_image_pixels=100))


def test_concurrent_pdfium_preflight_and_render_share_one_lifecycle_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Lock, get_ident
    from time import sleep

    import pypdfium2 as pdfium

    from loanreview.parsing.limits import preflight_pdf

    documents = [tmp_path / f"parallel-{index}.pdf" for index in range(4)]
    for document in documents:
        make_pdf(document, pages=2)
    original = pdfium.PdfDocument
    active: dict[int, int] = {}
    seen_threads: set[int] = set()
    tracking = Lock()
    start = Barrier(4)

    class GuardedDocument(original):
        def __init__(self, *args: object, **kwargs: object) -> None:
            with tracking:
                # Check before native code executes so this regression test itself
                # cannot expose PDFium to unsafe parallel entry if the lock is removed.
                assert not active, "native PDFium document lifecycles overlapped across threads"
                active[id(self)] = get_ident()
                seen_threads.add(get_ident())
            sleep(0.003)
            super().__init__(*args, **kwargs)

        def close(self, *args: object, **kwargs: object) -> object:
            try:
                return super().close(*args, **kwargs)
            finally:
                with tracking:
                    active.pop(id(self), None)

    monkeypatch.setattr(pdfium, "PdfDocument", GuardedDocument)

    def work(index: int) -> bool:
        start.wait(timeout=5)
        path = documents[index]
        for _ in range(2):
            assert len(preflight_pdf(path)) == 2
            output = render_page(path, 2, tmp_path / "parallel-cache")
            with Image.open(output) as rendered:
                assert rendered.size == (600, 900)
        return True

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(work, index) for index in range(4)]
        assert all(future.result(timeout=10) for future in futures)
    assert len(seen_threads) == 4
    assert active == {}
