from __future__ import annotations

import itertools
import math
import re
from pathlib import Path
from typing import Literal

import pdfplumber
from pydantic import BaseModel, ConfigDict, Field

from loanreview.parsing.limits import DEFAULT_LIMITS, MaterialError, preflight_pdf
from loanreview.schemas.common import BBox

from .limits import AGENT_LIMITS


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ref: str
    doc_id: str
    page: int = Field(ge=1)
    number: int = Field(ge=1)
    text: str
    bbox: BBox
    source: Literal["text_layer", "ocr"] = "text_layer"
    confidence: float = Field(default=1, ge=0, le=1)


def page_lines(path: Path, page: int, doc_id: str, doc: str) -> list[Line]:
    sizes = preflight_pdf(path, AGENT_LIMITS)
    if not 1 <= page <= len(sizes):
        raise MaterialError("页码超出范围")
    with pdfplumber.open(path) as pdf:
        current = pdf.pages[page - 1]
        width, height = sizes[page - 1]
        if abs(float(current.width) - width) > 1 or abs(float(current.height) - height) > 1:
            raise MaterialError("解析器页坐标不一致")
        words = current.extract_words(use_text_flow=False, keep_blank_chars=False, x_tolerance=1, y_tolerance=3)
        if len(words) > DEFAULT_LIMITS.max_page_words:
            raise MaterialError("页面词数超限")
        groups: list[list[dict]] = []
        for word in sorted(words, key=lambda value: (value["top"], value["x0"])):
            coords = [float(word[key]) for key in ("x0", "top", "x1", "bottom")]
            if not all(math.isfinite(value) for value in coords) or not (
                0 <= coords[0] <= coords[2] <= width and 0 <= coords[1] <= coords[3] <= height
            ):
                raise MaterialError("文本坐标不在可见页面内")
            if not groups or abs(float(groups[-1][0]["top"]) - float(word["top"])) > 3:
                groups.append([word])
            else:
                groups[-1].append(word)
        lines = []
        for number, group in enumerate(groups, 1):
            ordered = sorted(group, key=lambda value: value["x0"])
            text = str(ordered[0]["text"])
            for previous, word in itertools.pairwise(ordered):
                gap = float(word["x0"]) - float(previous["x1"])
                adjacent_chinese = re.search(r"[\u3400-\u9fff]$", text) and re.match(r"[\u3400-\u9fff]", word["text"])
                separator = " | " if gap > 12 else "" if adjacent_chinese and gap < 1.5 else " "
                text += separator + str(word["text"])
            lines.append(
                Line(
                    ref=f"{doc}:L{page}.{number}",
                    doc_id=doc_id,
                    page=page,
                    number=number,
                    text=text,
                    bbox=BBox(
                        x0=min(w["x0"] for w in group),
                        y0=min(w["top"] for w in group),
                        x1=max(w["x1"] for w in group),
                        y1=max(w["bottom"] for w in group),
                    ),
                )
            )
        current.close()
    return lines
