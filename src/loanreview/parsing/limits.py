"""Local material bounds shared by import, extraction and page rendering.

These bounds reduce accidental resource exhaustion. They are not a substitute
for isolating native PDF decoders in a separate restricted worker process.
"""

from __future__ import annotations

import math
import stat
import warnings
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, UnidentifiedImageError

from .pdfium_runtime import PDFIUM_LOCK


class MaterialError(ValueError):
    """An unsupported, invalid or oversized material; safe to report as input error."""


@dataclass(frozen=True)
class MaterialLimits:
    max_documents: int = 100
    max_file_bytes: int = 40 * 1024 * 1024
    max_case_bytes: int = 100 * 1024 * 1024
    max_metadata_bytes: int = 64 * 1024
    max_pdf_pages: int = 100
    max_case_pages: int = 300
    max_page_side_pt: float = 4000
    max_page_chars: int = 200000
    max_page_words: int = 50000
    max_page_objects: int = 50000
    max_form_depth: int = 8
    max_page_image_pixels: int = 50000000
    max_image_pixels: int = 25000000
    max_image_side: int = 15000
    max_render_pixels: int = 20000000
    max_render_scale: float = 3.0


DEFAULT_LIMITS = MaterialLimits()


def checked_file(path: Path, max_bytes: int) -> int:
    """Reject links and special files before opening them, then check encoded size."""
    try:
        attributes = path.lstat()
    except OSError as exc:
        raise MaterialError(f"Cannot access material: {path.name}") from exc
    if not stat.S_ISREG(attributes.st_mode):
        raise MaterialError(f"Material must be a regular file without symlinks: {path.name}")
    if not 0 < attributes.st_size <= max_bytes:
        raise MaterialError(f"Material file size must be between 1 and {max_bytes} bytes: {path.name}")
    return attributes.st_size


def source_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def validate_page_size(width: float, height: float, limits: MaterialLimits = DEFAULT_LIMITS) -> None:
    if not all(math.isfinite(value) and 0 < value <= limits.max_page_side_pt for value in (width, height)):
        raise MaterialError("PDF page size is invalid or exceeds the supported point dimensions")


def preflight_pdf(path: Path, limits: MaterialLimits = DEFAULT_LIMITS) -> list[tuple[float, float]]:
    with PDFIUM_LOCK:
        checked_file(path, limits.max_file_bytes)
        try:
            document = pdfium.PdfDocument(path)
            try:
                # Also refuse owner-password PDFs that can open with an empty user password.
                if pdfium.raw.FPDF_GetSecurityHandlerRevision(document.raw) >= 0:
                    raise MaterialError("Encrypted PDFs are not supported; provide an unencrypted copy")
                if not 1 <= len(document) <= limits.max_pdf_pages:
                    raise MaterialError(f"PDF must contain between 1 and {limits.max_pdf_pages} pages")
                sizes = []
                for index in range(len(document)):
                    page = document[index]
                    try:
                        width, height = page.get_size()
                        validate_page_size(width, height, limits)
                        sizes.append((width, height))
                        image_pixels = 0
                        for count, item in enumerate(page.get_objects(max_depth=limits.max_form_depth), 1):
                            if count > limits.max_page_objects:
                                raise MaterialError("PDF page exceeds the object count limit")
                            if item.type == pdfium.raw.FPDF_PAGEOBJ_FORM and item.level >= limits.max_form_depth - 1:
                                raise MaterialError("PDF form nesting exceeds the supported depth")
                            if isinstance(item, pdfium.PdfImage):
                                image_width, image_height = item.get_px_size()
                                pixels = image_width * image_height
                                image_pixels += pixels
                                if (
                                    pixels > limits.max_image_pixels
                                    or max(image_width, image_height) > limits.max_image_side
                                    or image_pixels > limits.max_page_image_pixels
                                ):
                                    raise MaterialError("Embedded PDF image exceeds the source pixel limit")
                        text_page = page.get_textpage()
                        try:
                            if text_page.count_chars() > limits.max_page_chars:
                                raise MaterialError(f"PDF page {index + 1} exceeds the text character limit")
                        finally:
                            text_page.close()
                    finally:
                        page.close()
                return sizes
            finally:
                document.close()
        except pdfium.PdfiumError as exc:
            if exc.err_code == pdfium.raw.FPDF_ERR_PASSWORD:
                raise MaterialError("Encrypted PDFs are not supported; provide an unencrypted copy") from exc
            raise MaterialError(f"Damaged or unsupported PDF: {path.name}") from exc


def validate_image(path: Path, limits: MaterialLimits = DEFAULT_LIMITS) -> None:
    checked_file(path, limits.max_file_bytes)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as image:
                width, height = image.size
                if image.format not in {"PNG", "JPEG"}:
                    raise MaterialError("Only genuine PNG or JPEG image materials are supported")
                if width * height > limits.max_image_pixels or max(width, height) > limits.max_image_side:
                    raise MaterialError(f"Image exceeds {limits.max_image_pixels} pixels or maximum side length")
                if getattr(image, "n_frames", 1) != 1:
                    raise MaterialError("Animated image materials are not supported")
                image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise MaterialError(f"Damaged, unsupported or oversized image: {path.name}") from exc
