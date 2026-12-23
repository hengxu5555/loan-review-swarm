"""Load source PDFs without consulting evaluation answers."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from PIL import Image

from loanreview.extraction.assemble import assemble_case
from loanreview.extraction.cache import extract_cached
from loanreview.extraction.llm_fallback import extract_missing_fields
from loanreview.extraction.seals import PageImage, SealDetectionConfig, detect_seals
from loanreview.llm.structured import StructuredClient
from loanreview.parsing.limits import (
    DEFAULT_LIMITS,
    MaterialError,
    MaterialLimits,
    checked_file,
    source_digest,
    validate_image,
)
from loanreview.parsing.ocr import OCRAdapter, OCRUnavailable, recognize_page
from loanreview.parsing.pdf_text import parse_pdf
from loanreview.parsing.render import render_page
from loanreview.schemas.document import Document, ExtractedField, TextBlock
from loanreview.schemas.facts import CaseFacts

from .classifier import TITLES, classify


@dataclass
class ParsedCase:
    facts: CaseFacts
    documents: list[Document]
    blocks: dict[str, list[TextBlock]]
    fields: dict[str, list[ExtractedField]]
    warnings: list[str]


def load_case_bundle(
    path: str | Path,
    case_id: str | None = None,
    review_date: date | None = None,
    *,
    limits: MaterialLimits = DEFAULT_LIMITS,
    ocr_adapter: OCRAdapter | None = None,
    seal_config: SealDetectionConfig | None = None,
    llm_client: StructuredClient | None = None,
) -> ParsedCase:
    root = Path(path).resolve()
    case_root = root.parent if root.name == "docs" else root
    docs_root = root if root.name == "docs" else root / "docs"
    if docs_root.is_symlink():
        raise MaterialError("Material directory cannot be a symlink")
    if not docs_root.is_dir():
        raise ValueError(f"material docs directory missing: {docs_root}")
    metadata_path = case_root / "case.json"
    if metadata_path.exists():
        checked_file(metadata_path, limits.max_metadata_bytes)
    metadata = json.loads(metadata_path.read_text()) if metadata_path.exists() else {}
    if not isinstance(metadata, dict):
        raise MaterialError("case.json must be a JSON object")
    case_id = case_id or case_root.name
    if review_date is None:
        if "review_date" not in metadata:
            raise ValueError("review_date is required; system date must never be substituted")
        if not isinstance(metadata["review_date"], str):
            raise MaterialError("case.json review_date must be an ISO date string")
        review_date = date.fromisoformat(metadata["review_date"])
    documents: list[Document] = []
    blocks: dict[str, list[TextBlock]] = {}
    fields: dict[str, list[ExtractedField]] = {}
    warnings: list[str] = []
    seen: set[str] = set()
    candidates = []
    total_bytes = 0
    for file in docs_root.iterdir():
        if file.suffix.lower() in {".pdf", ".png", ".jpg", ".jpeg"}:
            total_bytes += checked_file(file, limits.max_file_bytes)
            candidates.append(file)
            if len(candidates) > limits.max_documents or total_bytes > limits.max_case_bytes:
                raise MaterialError("Material package exceeds the document count or total byte limit")
        elif file.is_file():
            warnings.append(f"Unsupported material: {file.name}")
    total_pages = 0
    for file in sorted(candidates):
        if not file.is_file():
            continue
        if file.suffix.lower() not in {".pdf", ".png", ".jpg", ".jpeg"}:
            warnings.append(f"Unsupported material: {file.name}")
            continue
        if file.is_symlink():
            raise ValueError("symlink materials are not accepted")
        digest = source_digest(file)
        if digest in seen:
            warnings.append(f"Duplicate material skipped: {file.name}")
            continue
        seen.add(digest)
        doc_id = f"{case_id}:{digest[:12]}"
        page_images: dict[int, PageImage] = {}
        if file.suffix.lower() == ".pdf":
            parsed = parse_pdf(file, doc_id, limits=limits)
            doc_blocks, pages = parsed.blocks, parsed.pages
            source = "scanned" if len(parsed.scan_pages) == pages else "mixed" if parsed.scan_pages else "digital"
            page_sizes = parsed.page_sizes
            scan_pages = parsed.scan_pages
        else:
            validate_image(file, limits)
            doc_blocks, pages, source = [], 1, "scanned"
            with Image.open(file) as image:
                pixel_width, pixel_height = image.size
                dpi = image.info.get("dpi", (72, 72))
                if (
                    not isinstance(dpi, tuple)
                    or len(dpi) != 2
                    or not all(isinstance(v, (int, float)) and 20 <= v <= 2400 for v in dpi)
                ):
                    dpi = (72, 72)
                page_sizes = [(pixel_width * 72 / dpi[0], pixel_height * 72 / dpi[1])]
            page_images[1] = PageImage(file, page_sizes[0])
            scan_pages = [1]
        total_pages += pages
        if total_pages > limits.max_case_pages:
            raise MaterialError(f"Material package exceeds {limits.max_case_pages} total pages")
        for page_number in scan_pages:
            if ocr_adapter is None:
                warnings.append(f"{file.name}: OCR required for page {page_number}; OCR is not configured")
                continue
            try:
                if page_number not in page_images:
                    page_images[page_number] = PageImage(
                        render_page(file, page_number, scale=2.0, limits=limits), page_sizes[page_number - 1]
                    )
                page_image = page_images[page_number]
                recognized = recognize_page(
                    page_image.path, doc_id, page_number, adapter=ocr_adapter, page_size_pt=page_image.size_pt
                )
                if not recognized:
                    warnings.append(f"{file.name}: OCR produced no text on page {page_number}; manual review required")
                if (
                    len(recognized) > limits.max_page_words
                    or sum(len(b.text) for b in recognized) > limits.max_page_chars
                ):
                    raise OCRUnavailable("OCR adapter output exceeds the page text limit")
                block_ids = {block.block_id for block in doc_blocks}
                for block in recognized:
                    if block.doc_id != doc_id or block.page != page_number or block.source != "ocr":
                        raise OCRUnavailable("OCR adapter returned evidence for a different document or page")
                    if block.bbox.x1 > page_image.size_pt[0] or block.bbox.y1 > page_image.size_pt[1]:
                        raise OCRUnavailable("OCR adapter returned evidence outside the page")
                    if block.bbox.x0 >= block.bbox.x1 or block.bbox.y0 >= block.bbox.y1:
                        raise OCRUnavailable("OCR adapter returned an empty evidence region")
                    if block.block_id in block_ids:
                        raise OCRUnavailable("OCR adapter returned duplicate evidence identities")
                    block_ids.add(block.block_id)
                doc_blocks.extend(recognized)
            except (OCRUnavailable, MaterialError) as exc:
                warnings.append(f"{file.name}: page {page_number} OCR unavailable: {exc}")
        doc_blocks.sort(key=lambda block: (block.page, block.bbox.y0, block.bbox.x0))
        text = "\n".join(block.text for block in doc_blocks)
        doc_type, confidence = classify(file.name, text)
        title_blocks = [block for block in doc_blocks[:4] if TITLES.get(doc_type, "__unknown__") in block.text]
        if title_blocks:
            confidence = min(confidence, *(block.confidence for block in title_blocks))
        version = (
            "approved"
            if "版本：审批版" in text or "approved" in file.stem
            else "signed"
            if "版本：签署版" in text or "signed" in file.stem
            else "unknown"
        )
        document = Document(
            doc_id=doc_id,
            case_id=case_id,
            doc_type=doc_type,
            file_name=file.name,
            sha256=digest,
            pages=pages,
            source=source,
            version_label=version,
            classify_confidence=confidence,
        )
        documents.append(document)
        blocks[doc_id] = doc_blocks
        fields[doc_id] = extract_cached(document, doc_blocks, Path("var") / "extraction")
        fallback = extract_missing_fields(document, doc_blocks, fields[doc_id], client=llm_client)
        fields[doc_id].extend(fallback.fields)
        warnings.extend(f"{file.name}: {warning}" for warning in fallback.warnings)
        if seal_config is not None and seal_config.layout_confirmed:
            needed_pages = {
                pages if region.page == "last" else region.page for region in seal_config.regions.get(doc_type, ())
            }
            for page_number in needed_pages:
                if not 1 <= page_number <= pages:
                    warnings.append(f"{file.name}: configured signature page {page_number} is missing")
                    continue
                if page_number not in page_images:
                    page_images[page_number] = PageImage(
                        render_page(file, page_number, scale=2.0, limits=limits), page_sizes[page_number - 1]
                    )
            fields[doc_id].extend(detect_seals(document, page_images, seal_config))
    if not documents:
        raise ValueError("material package contains no supported documents")
    facts = assemble_case(case_id, review_date, documents, fields)
    updates = {name: metadata[name] for name in ("entrusted_payment_threshold",) if name in metadata}
    facts = CaseFacts.model_validate({**facts.model_dump(), **updates})
    return ParsedCase(facts=facts, documents=documents, blocks=blocks, fields=fields, warnings=warnings)


def load_case(
    path: str | Path,
    case_id: str | None = None,
    review_date: date | None = None,
    *,
    ocr_adapter: OCRAdapter | None = None,
    seal_config: SealDetectionConfig | None = None,
    llm_client: StructuredClient | None = None,
) -> CaseFacts:
    return load_case_bundle(
        path, case_id, review_date, ocr_adapter=ocr_adapter, seal_config=seal_config, llm_client=llm_client
    ).facts
