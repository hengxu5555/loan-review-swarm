"""Render bounded page images with a content-addressed cache."""

from __future__ import annotations

import math
from pathlib import Path
from tempfile import NamedTemporaryFile

import pypdfium2 as pdfium

from .limits import DEFAULT_LIMITS, MaterialError, MaterialLimits, preflight_pdf, source_digest
from .pdfium_runtime import PDFIUM_LOCK


def render_page(
    path: str | Path,
    page: int,
    cache_dir: str | Path = "var/pages",
    scale: float = 1.5,
    *,
    limits: MaterialLimits = DEFAULT_LIMITS,
) -> Path:
    with PDFIUM_LOCK:
        path = Path(path)
        if not math.isfinite(scale) or not 0 < scale <= limits.max_render_scale:
            raise MaterialError(f"render scale must be finite and no larger than {limits.max_render_scale}")
        sizes = preflight_pdf(path, limits)
        if not 1 <= page <= len(sizes):
            raise MaterialError("page out of range")
        width, height = sizes[page - 1]
        if math.ceil(width * scale) * math.ceil(height * scale) > limits.max_render_pixels:
            raise MaterialError("Rendered page exceeds the pixel limit")
        digest = source_digest(path)
        target = Path(cache_dir) / f"{digest}-p{page}-s{scale}.png"
        if target.exists():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        document = pdfium.PdfDocument(path)
        temporary: Path | None = None
        try:
            pdf_page = document[page - 1]
            try:
                bitmap = pdf_page.render(scale=scale)
                try:
                    with NamedTemporaryFile(dir=target.parent, suffix=".png", delete=False) as stream:
                        temporary = Path(stream.name)
                    bitmap.to_pil().save(temporary)
                    temporary.replace(target)
                finally:
                    bitmap.close()
            finally:
                pdf_page.close()
        except pdfium.PdfiumError as exc:
            raise MaterialError(f"PDF page rendering failed: {path.name}") from exc
        finally:
            document.close()
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return target
