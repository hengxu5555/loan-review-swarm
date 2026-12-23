"""Explicit, local OCR adapters; no network calls or automatic model downloads.

Tesseract TSV contract:
https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage#tsv-output
"""

from __future__ import annotations

import csv
import io
import math
import re
import shutil
import subprocess
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

from PIL import Image

from loanreview.schemas.common import BBox
from loanreview.schemas.document import TextBlock

from .limits import DEFAULT_LIMITS, MaterialLimits, validate_image, validate_page_size


class OCRUnavailable(RuntimeError):
    """OCR could not produce reliable local output; retain the manual-review path."""


class OCRAdapter(Protocol):
    @property
    def fingerprint(self) -> str: ...

    def recognize(
        self, image_path: Path, doc_id: str, page: int, page_size_pt: tuple[float, float]
    ) -> list[TextBlock]: ...


def _tsv_records(tsv: str) -> Iterator[dict]:
    if len(tsv) > 16 * 1024 * 1024:
        raise OCRUnavailable("OCR TSV output exceeds the size limit")
    try:
        yield from csv.DictReader(io.StringIO(tsv), delimiter="\t")
    except csv.Error as exc:
        raise OCRUnavailable("OCR returned malformed TSV output") from exc


def parse_tsv(
    tsv: str,
    doc_id: str,
    page: int,
    image_size: tuple[int, int],
    page_size_pt: tuple[float, float],
    limits: MaterialLimits = DEFAULT_LIMITS,
) -> list[TextBlock]:
    """Keep line evidence in PDF points; retain the least confident word in each line."""
    width, height = image_size
    page_width, page_height = page_size_pt
    validate_page_size(page_width, page_height, limits)
    lines: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    words = 0
    for row in _tsv_records(tsv):
        if row.get("level") != "5":
            continue
        if not isinstance(row.get("text"), str):
            raise OCRUnavailable("OCR returned malformed TSV text")
        if not row["text"].strip():
            continue
        try:
            x, y, w, h = (int(row[key]) for key in ("left", "top", "width", "height"))
            confidence = float(row["conf"])
            if not math.isfinite(confidence) or not 0 <= confidence <= 100:
                raise ValueError("invalid confidence")
            if not 0 <= x < x + w <= width or not 0 <= y < y + h <= height:
                raise ValueError("word lies outside the image")
            key = (row["block_num"], row["par_num"], row["line_num"])
        except (KeyError, ValueError, TypeError) as exc:
            raise OCRUnavailable("OCR returned invalid word coordinates or confidence") from exc
        lines[key].append({"x": x, "y": y, "w": w, "h": h, "conf": confidence / 100, "text": row["text"].strip()})
        words += 1
        if words > limits.max_page_words:
            raise OCRUnavailable("OCR word count exceeds the page limit")
    blocks = []
    for index, line in enumerate(
        sorted(lines.values(), key=lambda items: (min(w["y"] for w in items), min(w["x"] for w in items))), 1
    ):
        ordered = sorted(line, key=lambda word: word["x"])
        text = " ".join(word["text"] for word in ordered)
        # Tesseract emits a space between individual Chinese glyphs/colon. Remove only
        # these layout spaces, preserving whitespace between Latin words.
        text = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff：:])", "", text)
        blocks.append(
            TextBlock(
                doc_id=doc_id,
                page=page,
                block_id=f"{doc_id}:p{page}:ocr:{index}",
                source="ocr",
                text=text,
                confidence=min(word["conf"] for word in line),
                bbox=BBox(
                    x0=min(w["x"] for w in line) * page_width / width,
                    y0=min(w["y"] for w in line) * page_height / height,
                    x1=max(w["x"] + w["w"] for w in line) * page_width / width,
                    y1=max(w["y"] + w["h"] for w in line) * page_height / height,
                ),
            )
        )
    if sum(len(block.text) for block in blocks) > limits.max_page_chars:
        raise OCRUnavailable("OCR text exceeds the page character limit")
    return blocks


@dataclass(frozen=True)
class TesseractOCR:
    language: str = "chi_sim+eng"
    executable: str = "tesseract"
    timeout_seconds: float = 30.0
    page_segmentation_mode: int = 6
    tessdata_dir: str | None = None
    limits: MaterialLimits = DEFAULT_LIMITS

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*", self.language):
            raise ValueError("OCR languages must be explicit Tesseract language identifiers")
        if not 0 < self.timeout_seconds <= 120 or self.page_segmentation_mode not in range(14):
            raise ValueError("invalid OCR timeout or segmentation mode")

    def _base_command(self) -> list[str]:
        executable = shutil.which(self.executable)
        if executable is None:
            raise OCRUnavailable("Tesseract executable is not installed or configured")
        command = [executable]
        if self.tessdata_dir is not None:
            directory = Path(self.tessdata_dir).resolve()
            if not directory.is_dir():
                raise OCRUnavailable("Configured local tessdata directory does not exist")
            command.extend(["--tessdata-dir", str(directory)])
        return command

    @property
    def fingerprint(self) -> str:
        return f"tesseract-tsv-v1:{self.executable}:{self.language}:{self.page_segmentation_mode}:{self.tessdata_dir}"

    def available_languages(self) -> set[str]:
        try:
            result = subprocess.run(
                [*self._base_command(), "--list-langs"],
                capture_output=True,
                text=True,
                timeout=min(5.0, self.timeout_seconds),
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise OCRUnavailable("Local Tesseract language inspection failed") from exc
        if result.returncode:
            raise OCRUnavailable("Local Tesseract language inspection failed")
        return {line.strip() for line in result.stdout.splitlines() if re.fullmatch(r"[A-Za-z0-9_]+", line.strip())}

    def recognize(self, image_path: Path, doc_id: str, page: int, page_size_pt: tuple[float, float]) -> list[TextBlock]:
        validate_image(image_path, self.limits)
        missing = set(self.language.split("+")) - self.available_languages()
        if missing:
            raise OCRUnavailable("Tesseract language data is missing: " + ", ".join(sorted(missing)))
        with Image.open(image_path) as image:
            dimensions = image.size
        with TemporaryDirectory(prefix="loanreview-ocr-") as directory:
            output = Path(directory) / "page"
            command = [
                *self._base_command(),
                str(image_path.resolve()),
                str(output),
                "-l",
                self.language,
                "--psm",
                str(self.page_segmentation_mode),
                "--oem",
                "1",
                "-c",
                "tessedit_create_tsv=1",
            ]
            try:
                # Bounded input image and timeout; no shell, URLs, cloud calls or custom configs.
                result = subprocess.run(
                    command,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=self.timeout_seconds,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise OCRUnavailable("Local Tesseract OCR timed out or failed") from exc
            tsv_path = output.with_suffix(".tsv")
            if result.returncode or not tsv_path.is_file():
                raise OCRUnavailable("Local Tesseract OCR failed to produce TSV output")
            if tsv_path.stat().st_size > 16 * 1024 * 1024:
                raise OCRUnavailable("OCR TSV output exceeds the size limit")
            try:
                tsv = tsv_path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise OCRUnavailable("OCR TSV output is unreadable") from exc
            return parse_tsv(tsv, doc_id, page, dimensions, page_size_pt, self.limits)


def recognize_page(
    image_path: Path,
    doc_id: str,
    page: int,
    *,
    adapter: OCRAdapter | None = None,
    page_size_pt: tuple[float, float] | None = None,
) -> list[TextBlock]:
    if adapter is None or page_size_pt is None:
        raise OCRUnavailable(f"OCR not configured; manual transcription required for {doc_id} page {page}")
    return adapter.recognize(image_path, doc_id, page, page_size_pt)
