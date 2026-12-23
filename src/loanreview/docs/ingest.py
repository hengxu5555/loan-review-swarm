"""Register source material without classification or field extraction."""

from datetime import date
from pathlib import Path

from PIL import Image

from loanreview.ingest.loader import ParsedCase
from loanreview.parsing.limits import MaterialError, checked_file, source_digest, validate_image
from loanreview.parsing.pdf_text import parse_pdf
from loanreview.schemas import CaseFacts, DocType, Document

from .limits import AGENT_LIMITS


def load_agent_bundle(path: str | Path, case_id: str, review_date: date) -> ParsedCase:
    root = Path(path)
    source = root / "docs" if (root / "docs").is_dir() else root
    if source.is_symlink() or not source.is_dir():
        raise MaterialError("材料目录必须是普通目录")
    files = sorted(p for p in source.iterdir() if p.suffix.lower() in {".pdf", ".png", ".jpg", ".jpeg"})
    if not files or len(files) > 60:
        raise MaterialError("材料数量必须为1至60")
    if sum(checked_file(p, AGENT_LIMITS.max_file_bytes) for p in files) > AGENT_LIMITS.max_case_bytes:
        raise MaterialError("材料总大小超限")
    documents, blocks, warnings = [], {}, []
    seen: set[str] = set()
    total = 0
    for file in files:
        digest = source_digest(file)
        if digest in seen:
            warnings.append(f"重复材料已忽略：{file.name}")
            continue
        seen.add(digest)
        doc_id = f"{case_id}:{digest[:12]}"
        if file.suffix.lower() == ".pdf":
            parsed = parse_pdf(file, doc_id, limits=AGENT_LIMITS)
            pages = parsed.pages
            doc_blocks = parsed.blocks
            scanned = sum(sum(len(b.text) for b in doc_blocks if b.page == page) < 20 for page in range(1, pages + 1))
        else:
            validate_image(file, AGENT_LIMITS)
            with Image.open(file) as image:
                image.verify()
            doc_blocks, pages, scanned = [], 1, 1
        total += pages
        if total > AGENT_LIMITS.max_case_pages:
            raise MaterialError("材料总页数超限")
        documents.append(
            Document(
                doc_id=doc_id,
                case_id=case_id,
                doc_type=DocType.OTHER,
                file_name=file.name,
                sha256=digest,
                pages=pages,
                source="scanned" if scanned == pages else "mixed" if scanned else "digital",
                classify_confidence=0,
            )
        )
        blocks[doc_id] = doc_blocks
    return ParsedCase(
        CaseFacts(case_id=case_id, review_date=review_date, documents=documents), documents, blocks, {}, warnings
    )
