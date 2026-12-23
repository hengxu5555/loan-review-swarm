"""Conservative visible-mark inspection anchored to actual signature label lines.

Generic uploads get positive evidence only for an unambiguous visible mark.
A blank estimated region cannot establish absence in an unknown layout.
"""

import math
import re
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageOps

from loanreview.extraction.seals import PageImage, _components, _visible_mark
from loanreview.schemas import BBox, Document, Evidence, ExtractedField

from .lines import Line

LABELS = {
    "borrower_seal": r"(?:借款人|买受人|买方).{0,16}(?:盖章|公章|签章)",
    "counterparty_seal": r"(?:贷款人|保证人|抵押人|出卖人|卖方).{0,16}(?:盖章|公章|签章)",
    "legal_rep_signature": r"(?:法定代表人|授权代表|负责人).{0,16}(?:签字|签名)",
}


@dataclass(frozen=True)
class SealObservation:
    field: ExtractedField
    label_ref: str | None


def inspect_document(document: Document, lines: list[Line], image: PageImage) -> list[SealObservation]:
    page = lines[0].page if lines else document.pages
    labels = {role: [line for line in lines if re.search(pattern, line.text)] for role, pattern in LABELS.items()}
    with Image.open(image.path) as original:
        picture = ImageOps.contain(original.convert("RGB"), (1400, 1400))
    width, height = picture.size
    sx, sy = width / image.size_pt[0], height / image.size_pt[1]
    pixels = picture.load()
    red = [
        pixels[x, y][0] > 110 and pixels[x, y][0] - pixels[x, y][1] > 45 and pixels[x, y][0] - pixels[x, y][2] > 35
        for y in range(height)
        for x in range(width)
    ]
    rings: list[BBox] = []
    for component in _components(red, width, height):
        x0, x1 = min(p[0] for p in component), max(p[0] for p in component)
        y0, y1 = min(p[1] for p in component), max(p[1] for p in component)
        span_x, span_y = x1 - x0 + 1, y1 - y0 + 1
        if not (18 <= span_x / sx <= 180 and 18 <= span_y / sy <= 180 and 0.75 <= span_x / span_y <= 1.33):
            continue
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        ring_fraction = sum(
            0.80 <= math.hypot((x - cx) / (span_x / 2), (y - cy) / (span_y / 2)) <= 1.15 for x, y in component
        ) / len(component)
        if ring_fraction >= 0.8 and 0.015 <= len(component) / (span_x * span_y) <= 0.35:
            rings.append(BBox(x0=x0 / sx, y0=y0 / sy, x1=(x1 + 1) / sx, y1=(y1 + 1) / sy))
    # Each component can support only one unambiguous label/role.
    assignments: dict[str, list[BBox]] = {role: [] for role in LABELS}
    for box in rings:
        candidates = []
        for role, candidates_lines in labels.items():
            if role == "legal_rep_signature" or len(candidates_lines) != 1:
                continue
            line = candidates_lines[0]
            dx = max(line.bbox.x0 - box.x1, box.x0 - line.bbox.x1, 0)
            dy = max(line.bbox.y0 - box.y1, box.y0 - line.bbox.y1, 0)
            distance = math.hypot(dx, dy)
            if distance <= 200:
                candidates.append((distance, role))
        candidates.sort()
        if candidates and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] >= 30):
            assignments[candidates[0][1]].append(box)
    result = []
    for role, label_lines in labels.items():
        label = label_lines[0] if len(label_lines) == 1 else None
        box = label.bbox if label else BBox(x0=0, y0=0, x1=0, y1=0)
        value, confidence, reason = None, 0.0, "未能唯一定位签章标签或可见印迹"
        if label and label.confidence >= 0.8:
            if role != "legal_rep_signature" and len(assignments[role]) == 1:
                box = assignments[role][0]
                value, confidence, reason = True, min(0.86, label.confidence), "标签邻近有独立红色闭合环状印迹"
            elif role == "legal_rep_signature":
                x0, y0 = label.bbox.x1, label.bbox.y0
                x1, y1 = min(x0 + 200, image.size_pt[0]), min(y0 + 60, image.size_pt[1])
                if x1 - x0 >= 60 and y1 - y0 >= 20:
                    box = BBox(x0=x0, y0=y0, x1=x1, y1=y1)
                    masked = picture.copy()
                    painter = ImageDraw.Draw(masked)
                    for line in lines:
                        painter.rectangle(
                            (
                                line.bbox.x0 * sx - 1,
                                line.bbox.y0 * sy - 1,
                                line.bbox.x1 * sx + 1,
                                line.bbox.y1 * sy + 1,
                            ),
                            fill="white",
                        )
                    crop = masked.crop((x0 * sx, y0 * sy, x1 * sx, y1 * sy))
                    mark, _, _ = _visible_mark(crop, role)
                    if mark is True:
                        value, confidence, reason = (
                            True,
                            min(0.81, label.confidence),
                            "标签右侧排除文本后存在连续深色笔画",
                        )
        key = "seals." + role
        description = f"图像可见性：{reason}；仅检查可见标记，不验证真伪、签署人身份或法律效力。"
        evidence = (
            Evidence(
                doc_id=document.doc_id,
                page=page,
                bbox=box,
                text=description,
                field_key=key,
                ref=label.ref if label else None,
            )
            if label
            else None
        )
        result.append(
            SealObservation(
                ExtractedField(
                    doc_id=document.doc_id,
                    field_key=key,
                    value=value,
                    value_type="bool" if value is not None else "null",
                    evidence=evidence,
                    confidence=confidence,
                    extractor="vision",
                ),
                label.ref if label else None,
            )
        )
    return result
