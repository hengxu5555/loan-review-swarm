"""Extract text lines; empty pages are explicitly flagged for OCR."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import pdfplumber

from loanreview.schemas.common import BBox
from loanreview.schemas.document import TextBlock

from .limits import DEFAULT_LIMITS, MaterialError, MaterialLimits, preflight_pdf, validate_page_size


@dataclass(frozen=True)
class ParsedDocument:
    blocks: list[TextBlock]
    page_sizes: list[tuple[float, float]]
    scan_pages: list[int]

    @property
    def pages(self) -> int:
        return len(self.page_sizes)


def parse_pdf(path: str | Path, doc_id: str, *, limits: MaterialLimits = DEFAULT_LIMITS) -> ParsedDocument:
    path = Path(path)
    native_sizes = preflight_pdf(path, limits)
    try:
        return _extract_pdf(path, doc_id, native_sizes, limits)
    except MaterialError:
        raise
    except Exception as exc:
        raise MaterialError(f"PDF text parsing failed: {path.name}") from exc


def _extract_pdf(
    path: Path, doc_id: str, native_sizes: list[tuple[float, float]], limits: MaterialLimits
) -> ParsedDocument:
    blocks: list[TextBlock] = []
    sizes: list[tuple[float, float]] = []
    scanned: list[int] = []
    with pdfplumber.open(path) as pdf:
        if len(pdf.pages) != len(native_sizes):
            raise MaterialError("PDF parsers disagree on page count; manual normalization is required")
        for page_number, page in enumerate(pdf.pages, 1):
            width, height = float(page.width), float(page.height)
            validate_page_size(width, height, limits)
            if not all(
                abs(left - right) <= 1
                for left, right in zip((width, height), native_sizes[page_number - 1], strict=True)
            ):
                raise MaterialError("PDF page coordinate systems disagree; manual normalization is required")
            sizes.append((width, height))
            if len(page.chars) > limits.max_page_chars:
                raise MaterialError(f"PDF page {page_number} exceeds the text character limit")
            words = page.extract_words(x_tolerance=2, y_tolerance=3, keep_blank_chars=True)
            if len(words) > limits.max_page_words:
                raise MaterialError(f"PDF page {page_number} exceeds the word limit")
            for word in words:
                coordinates = [float(word[key]) for key in ("x0", "top", "x1", "bottom")]
                if not all(math.isfinite(number) for number in coordinates):
                    raise MaterialError("Non-finite PDF text coordinates cannot form evidence")
                x0, y0, x1, y1 = coordinates
                if not (0 <= x0 <= x1 <= width and 0 <= y0 <= y1 <= height):
                    raise MaterialError("PDF text lies outside the visible page; manual normalization is required")
            if not words:
                scanned.append(page_number)
                page.close()
                continue
            lines: list[list[dict]] = []
            for word in sorted(words, key=lambda w: (round(w["top"] / 3), w["x0"])):
                if not lines or abs(word["top"] - lines[-1][0]["top"]) > 3:
                    lines.append([word])
                else:
                    lines[-1].append(word)
            for sequence, line in enumerate(lines, 1):
                ordered = sorted(line, key=lambda w: w["x0"])
                blocks.append(
                    TextBlock(
                        doc_id=doc_id,
                        page=page_number,
                        block_id=f"{doc_id}:p{page_number}:{sequence}",
                        bbox=BBox(
                            x0=min(w["x0"] for w in line),
                            y0=min(w["top"] for w in line),
                            x1=max(w["x1"] for w in line),
                            y1=max(w["bottom"] for w in line),
                        ),
                        text=" ".join(w["text"] for w in ordered),
                    )
                )
            page.close()
    if not sizes:
        raise ValueError(f"PDF has no pages: {path}")
    return ParsedDocument(blocks=blocks, page_sizes=sizes, scan_pages=scanned)
