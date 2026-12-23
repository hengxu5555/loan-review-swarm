"""Field anchors are matched against actual parsed source lines."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml

from loanreview.schemas.common import Evidence
from loanreview.schemas.document import Document, ExtractedField, TextBlock

from .normalizers import _cn_integer, cn_amount_to_decimal, normalize_date


def load_spec(doc_type: str) -> dict:
    path = Path(__file__).parent / "specs" / f"{doc_type}.yaml"
    if not path.exists():
        return {"version": 1, "fields": []}
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _definitions(spec: dict, blocks: list[TextBlock]) -> list[dict]:
    definitions = {entry["key"]: dict(entry) for entry in spec["fields"]}
    for repeating in spec.get("repeating_fields", []):
        counter = 0
        for block in blocks:
            parts = re.split(r"[:：]", block.text, maxsplit=1)
            if len(parts) != 2:
                continue
            label = parts[0].strip()
            match = re.fullmatch(repeating["label_pattern"], label)
            if not match:
                continue
            groups = match.groupdict()
            if "index" in groups:
                raw_index = groups["index"]
                number = (
                    (int(raw_index) if raw_index.isdigit() else _cn_integer(raw_index)) if raw_index else counter + 1
                )
                if not 1 <= number <= 200:
                    continue
                key = repeating["key_pattern"].format(index=number - 1)
                counter += 1
            else:
                key = repeating["key_pattern"].format(label=groups["label"])
            existing = definitions.get(key)
            if existing is None or "selected_blocks" not in existing:
                existing = {"key": key, "type": repeating["type"], "hints": [], "selected_blocks": []}
                definitions[key] = existing
            existing["hints"].append(label)
            existing["selected_blocks"].append(block.block_id)
    return list(definitions.values())


def extract_fields(document: Document, blocks: list[TextBlock]) -> list[ExtractedField]:
    result: list[ExtractedField] = []
    for field in _definitions(load_spec(document.doc_type.value), blocks):
        matches: list[tuple[TextBlock, str]] = []
        for block in blocks:
            if "selected_blocks" in field and block.block_id not in field["selected_blocks"]:
                continue
            for hint in field["hints"]:
                pattern = r"^\s*" + re.escape(hint) + r"\s*[:：]\s*(.*?)\s*$"
                match = re.match(pattern, block.text)
                if match:
                    matches.append((block, match[1]))
                    break
        if not matches:
            continue
        block, raw = matches[0]
        kind = field["type"]
        value: str | Decimal | int | bool | object = raw
        confidence = min(0.99, *(matched_block.confidence for matched_block, _ in matches))
        if not raw.strip():
            value, kind, confidence = None, "null", 0.0
        try:
            if kind == "decimal":
                value = cn_amount_to_decimal(raw.rstrip("%"))
            elif kind == "date":
                value = normalize_date(raw)
            elif kind == "int":
                value = int(raw)
            elif kind == "bool":
                if raw not in {"是", "否", "true", "false"}:
                    raise ValueError("unknown boolean")
                value = raw in {"是", "true"}
        except (ValueError, InvalidOperation):
            value, kind, confidence = None, "null", 0.0
        if len({text for _, text in matches}) > 1:
            # Conflicting anchors must not silently select one high-confidence value.
            raw = "extraction_conflict: " + " | ".join(text for _, text in matches)
            confidence = min(confidence, 0.5)
        # Uppercase amount wins only when explicitly anchored to the same field label.
        if field["type"] == "decimal":
            upper_hint = field["hints"][0] + "（大写）"
            upper = next((b for b in blocks if b.text.startswith(upper_hint + "：")), None)
            if upper:
                try:
                    upper_value = cn_amount_to_decimal(upper.text.split("：", 1)[1])
                except ValueError:
                    raw += " | extraction_conflict: invalid uppercase amount"
                    confidence = 0.0
                    upper_value = None
                if upper_value is not None and value != upper_value:
                    raw += " | extraction_conflict: " + upper.text
                    value, kind, confidence, block = (
                        upper_value,
                        "decimal",
                        min(confidence, upper.confidence, 0.5),
                        upper,
                    )
        result.append(
            ExtractedField(
                doc_id=document.doc_id,
                field_key=field["key"],
                value=value,
                value_type=kind,
                raw_text=raw,
                confidence=confidence,
                evidence=Evidence(
                    doc_id=document.doc_id,
                    page=block.page,
                    bbox=block.bbox,
                    text=block.text[:2000],
                    field_key=field["key"],
                ),
            )
        )
    return result
