"""Image-based presence checks in explicitly configured signature regions.

This detector only reports visible marks. It cannot authenticate a seal or a
signature, establish signer identity, or determine legal effectiveness.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps

from loanreview.schemas.common import BBox, DocType, Evidence
from loanreview.schemas.document import Document, ExtractedField

SEAL_FIELDS = {"borrower_seal", "legal_rep_signature", "counterparty_seal"}


@dataclass(frozen=True)
class PageImage:
    path: Path
    size_pt: tuple[float, float]


@dataclass(frozen=True)
class SealRegion:
    field_key: str
    page: int | Literal["last"]
    # Normalized top-left coordinates, never taken from uploaded case metadata.
    box: tuple[float, float, float, float]

    def __post_init__(self) -> None:
        if self.field_key not in SEAL_FIELDS:
            raise ValueError("unknown seal field")
        if self.page != "last" and (not isinstance(self.page, int) or self.page < 1):
            raise ValueError("seal page must be one-based or last")
        x0, y0, x1, y1 = self.box
        if not all(math.isfinite(v) for v in self.box) or not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError("seal region must be a nonempty normalized page rectangle")


@dataclass(frozen=True)
class SealDetectionConfig:
    layout_id: str
    regions: dict[DocType, tuple[SealRegion, ...]] = field(default_factory=dict)
    min_confidence: float = 0.8
    # Known layout must be selected by trusted server configuration, never by a document's label.
    layout_confirmed: bool = False

    def __post_init__(self) -> None:
        if not self.layout_id or not 0.8 <= self.min_confidence <= 1:
            raise ValueError("seal detection requires a named layout and confidence threshold >= .8")
        for regions in self.regions.values():
            if len({region.field_key for region in regions}) != len(regions):
                raise ValueError("each seal field must have one unambiguous configured region")


def synthetic_demo_seal_config() -> SealDetectionConfig:
    """Explicit opt-in for the repository's A4 synthetic layout; not a generic template."""
    width, height = 595.2755905511812, 841.8897637795277
    regions = (
        SealRegion("borrower_seal", "last", (90 / width, (height - 136) / height, 170 / width, (height - 56) / height)),
        SealRegion(
            "counterparty_seal", "last", (260 / width, (height - 136) / height, 340 / width, (height - 56) / height)
        ),
        SealRegion(
            "legal_rep_signature", "last", (415 / width, (height - 108) / height, 515 / width, (height - 66) / height)
        ),
    )
    return SealDetectionConfig(
        layout_id="synthetic-a4-v1",
        layout_confirmed=True,
        regions={
            kind: regions
            for kind in (
                DocType.LOAN_CONTRACT,
                DocType.GUARANTEE_CONTRACT,
                DocType.MORTGAGE_CONTRACT,
                DocType.TRADE_CONTRACT,
            )
        },
    )


def _components(mask: list[bool], width: int, height: int) -> list[list[tuple[int, int]]]:
    pending = bytearray(mask)
    result = []
    for index, active in enumerate(pending):
        if not active:
            continue
        pending[index] = 0
        stack = [index]
        points = []
        while stack:
            current = stack.pop()
            x, y = current % width, current // width
            points.append((x, y))
            for nx, ny in (
                (x - 1, y),
                (x + 1, y),
                (x, y - 1),
                (x, y + 1),
                (x - 1, y - 1),
                (x + 1, y - 1),
                (x - 1, y + 1),
                (x + 1, y + 1),
            ):
                if 0 <= nx < width and 0 <= ny < height:
                    next_index = ny * width + nx
                    if pending[next_index]:
                        pending[next_index] = 0
                        stack.append(next_index)
        if len(points) >= 12:
            result.append(points)
    return result


def _visible_mark(crop: Image.Image, kind: str) -> tuple[bool | None, float, str]:
    if min(crop.size) < 30:
        return None, 0, "签章区域分辨率不足"
    crop = ImageOps.contain(crop.convert("RGB"), (320, 320))
    width, height = crop.size
    pixel_access = crop.load()
    pixels = [pixel_access[x, y] for y in range(height) for x in range(width)]
    dark = [max(pixel) < 155 for pixel in pixels]
    red = [r > 110 and r - g > 45 and r - b > 35 and r > g * 1.3 for r, g, b in pixels]
    ink = [is_dark or is_red for is_dark, is_red in zip(dark, red, strict=True)]
    light_ratio = sum(min(pixel) > 220 for pixel in pixels) / len(pixels)
    ink_ratio = sum(ink) / len(pixels)
    if light_ratio > 0.985 and ink_ratio < 0.001:
        return False, 0.94, "已配置签章区域为空白，未检出可见笔迹"
    if light_ratio < 0.60 or ink_ratio > 0.40:
        return None, 0.2, "区域背景或污损影响可见性判断"
    mask = dark if kind == "legal_rep_signature" else red
    for component in sorted(_components(mask, width, height), key=len, reverse=True)[:8]:
        x0, x1 = min(p[0] for p in component), max(p[0] for p in component)
        y0, y1 = min(p[1] for p in component), max(p[1] for p in component)
        span_x, span_y = x1 - x0 + 1, y1 - y0 + 1
        density = len(component) / (span_x * span_y)
        if kind == "legal_rep_signature":
            if (
                span_x >= width * 0.45
                and span_y >= height * 0.20
                and 1.5 <= span_x / span_y <= 10
                and 0.015 <= density <= 0.35
            ):
                return True, 0.86, "签字区域存在连续非直线深色笔画"
        elif (
            span_x >= width * 0.45
            and span_y >= height * 0.45
            and 0.70 <= span_x / span_y <= 1.40
            and 0.015 <= density <= 0.35
        ):
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            ring = sum(
                0.80 <= math.hypot((x - cx) / (span_x / 2), (y - cy) / (span_y / 2)) <= 1.15 for x, y in component
            ) / len(component)
            if ring >= 0.80:
                return True, 0.90, "印章区域存在红色闭合环状印迹"
    return None, 0.4, "存在图像内容，但无法可靠区分签章笔迹与文字或其他图形"


def detect_seals(
    document: Document, images: dict[int, PageImage], config: SealDetectionConfig | None = None
) -> list[ExtractedField]:
    if config is None or not config.layout_confirmed:
        return []
    fields = []
    for region in config.regions.get(document.doc_type, ()):
        page = document.pages if region.page == "last" else region.page
        page_image = images.get(page)
        if page_image is None:
            continue
        width_pt, height_pt = page_image.size_pt
        x0, y0, x1, y1 = region.box
        bbox = BBox(x0=x0 * width_pt, y0=y0 * height_pt, x1=x1 * width_pt, y1=y1 * height_pt)
        with Image.open(page_image.path) as image:
            width, height = image.size
            crop = image.crop(
                (math.floor(x0 * width), math.floor(y0 * height), math.ceil(x1 * width), math.ceil(y1 * height))
            )
            value, confidence, reason = _visible_mark(crop, region.field_key)
        if confidence < config.min_confidence:
            value = None
        text = f"图像可见性：{reason}；仅检查可见标记，不验证真伪、签署人身份或法律效力。"
        key = "seals." + region.field_key
        fields.append(
            ExtractedField(
                doc_id=document.doc_id,
                field_key=key,
                value=value,
                value_type="bool" if value is not None else "null",
                confidence=confidence,
                extractor="vision",
                raw_text=f"{config.layout_id}: {text}",
                evidence=Evidence(doc_id=document.doc_id, page=page, bbox=bbox, text=text, field_key=key),
            )
        )
    return fields
