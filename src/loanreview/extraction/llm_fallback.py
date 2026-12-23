"""Optional, source-verified extraction for fields not produced by the rules.

The model proposes literal spans, never evidence coordinates or review decisions.
Rule outputs (including ambiguous/null outputs) always take precedence.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from loanreview.llm.structured import ModelUnavailable, StructuredClient, call_structured
from loanreview.schemas.common import Evidence
from loanreview.schemas.document import Document, ExtractedField, TextBlock

from .normalizers import cn_amount_to_decimal, normalize_date
from .rule_extractor import _definitions, load_spec

MAX_BLOCKS = 256
MAX_INPUT_CHARS = 48_000
MAX_BLOCK_CHARS = 2_000
PROMPT_PATH = Path(__file__).parent / "prompts" / "missing_fields.md"


class FieldProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_key: StrictStr = Field(min_length=1, max_length=160)
    block_id: StrictStr = Field(min_length=1, max_length=256)
    value: StrictStr = Field(min_length=1, max_length=1_000)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)


class ProposedFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: list[FieldProposal] = Field(default_factory=list, max_length=200)


@dataclass
class FallbackExtraction:
    fields: list[ExtractedField] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def _eligible_block(definition: dict, block: TextBlock) -> bool:
    if "selected_blocks" in definition and block.block_id not in definition["selected_blocks"]:
        return False
    text = _compact(block.text)
    return any(
        re.search(re.escape(_compact(hint)) + r"(?=[:：=]|约定为|确定为|记载为|为|是)", text)
        for hint in definition.get("hints", [])
        if hint
    )


def _literal_supported(value: str, block: TextBlock, definition: dict) -> bool:
    """Require a complete copied span after a declared field cue in this block."""
    text, span = _compact(block.text), _compact(value)
    if not span:
        return False
    supported: list[bool] = []
    for hint in definition.get("hints", []):
        cue = _compact(hint)
        if not cue:
            continue
        for cue_match in re.finditer(re.escape(cue), text):
            suffix = text[cue_match.end() :]
            if not re.match(r"[:：=]|约定为|确定为|记载为|为|是", suffix):
                continue
            found = False
            for match in re.finditer(re.escape(span), suffix):
                bridge = suffix[: match.start()]
                if definition["type"] == "decimal":
                    bridge = bridge.removesuffix("人民币")
                # Keep the source role attached to the value. For example,
                # 借款人统一社会信用代码 cannot support a borrower_name proposal,
                # and a later unrelated amount in the line cannot be selected.
                if not re.fullmatch(r"(?:[:：=]|约定为|确定为|记载为|为|是)*", bridge):
                    continue
                after = suffix[match.end()] if match.end() < len(suffix) else ""
                if after and (after.isalnum() or after in ".-_%％"):
                    # Do not truncate an account/name/number, omit an amount
                    # multiplier (万/亿) or discard cents/percent suffixes.
                    continue
                if re.match(r"[,，][0-9]", suffix[match.end() :]):
                    continue
                found = True
                break
            supported.append(found)
    return bool(supported) and all(supported)


def _normalize(value: str, kind: str) -> str | Decimal | date | int | bool:
    if kind == "str":
        return value.strip()
    if kind == "decimal":
        return cn_amount_to_decimal(value.rstrip("%％"))
    if kind == "date":
        return normalize_date(value)
    if kind == "int":
        compact = _compact(value)
        if not re.fullmatch(r"[0-9]{1,9}", compact):
            raise ValueError("not a literal integer")
        return int(compact)
    if kind == "bool":
        if value not in {"是", "否", "true", "false"}:
            raise ValueError("not an explicit boolean")
        return value in {"是", "true"}
    raise ValueError("unsupported field type")


def extract_missing_fields(
    document: Document,
    blocks: list[TextBlock],
    existing: list[ExtractedField],
    *,
    client: StructuredClient | None = None,
) -> FallbackExtraction:
    result = FallbackExtraction()
    if client is None:
        return result
    occupied = {item.field_key for item in existing}
    definitions = {
        item["key"]: item
        for item in _definitions(load_spec(document.doc_type.value), blocks)
        if item["key"] not in occupied
        and not item["key"].startswith("seals.")
        and item.get("extractor") != "vision"
        and item["type"] in {"str", "decimal", "date", "int", "bool"}
    }
    if not definitions:
        return result
    ids = Counter(block.block_id for block in blocks)
    candidates: dict[str, TextBlock] = {}
    for block in blocks:
        if block.doc_id != document.doc_id or not 1 <= block.page <= document.pages or ids[block.block_id] != 1:
            result.warnings.append("LLM extraction skipped invalid or duplicate source block identity")
            continue
        if len(block.text) > MAX_BLOCK_CHARS:
            result.warnings.append("LLM extraction skipped a source block exceeding the evidence text limit")
            continue
        if any(_eligible_block(item, block) for item in definitions.values()):
            candidates[block.block_id] = block
    allowed = {
        key: item for key, item in definitions.items() if any(_eligible_block(item, b) for b in candidates.values())
    }
    if not allowed:
        return result
    if len(candidates) > MAX_BLOCKS or sum(len(block.text) for block in candidates.values()) > MAX_INPUT_CHARS:
        result.warnings.append("LLM extraction input exceeds the bounded document context; manual review required")
        return result
    data = {
        "extractor_version": "literal-fallback-v1",
        "doc_id": document.doc_id,
        "source_sha256": document.sha256,
        "doc_type": document.doc_type.value,
        "allowed_fields": [
            {
                "field_key": key,
                "value_type": item["type"],
                "source_cues": item["hints"],
                "allowed_block_ids": [b.block_id for b in candidates.values() if _eligible_block(item, b)],
            }
            for key, item in allowed.items()
        ],
        "blocks": [
            {"block_id": block.block_id, "text": block.text, "source_confidence": block.confidence}
            for block in candidates.values()
        ],
    }
    try:
        response = call_structured(
            client=client,
            schema=ProposedFields,
            prompt=PROMPT_PATH.read_text(encoding="utf-8"),
            data=data,
            model=client.settings.llm_model_extract or None,
        )
    except (ModelUnavailable, OSError):
        # Do not expose backend responses, endpoint credentials or document text.
        result.warnings.append("LLM extraction unavailable; missing fields require manual review")
        return result
    counts = Counter(item.field_key for item in response.value.fields)
    for proposal in response.value.fields:
        definition = allowed.get(proposal.field_key)
        block = candidates.get(proposal.block_id)
        if (
            definition is None
            or block is None
            or counts[proposal.field_key] != 1
            or not _eligible_block(definition, block)
            or any(
                not _literal_supported(proposal.value, candidate, definition)
                for candidate in candidates.values()
                if _eligible_block(definition, candidate)
            )
        ):
            result.warnings.append("LLM extraction rejected an unsupported, duplicate or ungrounded field proposal")
            continue
        try:
            value = _normalize(proposal.value, definition["type"])
            extracted = ExtractedField(
                doc_id=document.doc_id,
                field_key=proposal.field_key,
                value=value,
                value_type=definition["type"],
                raw_text=proposal.value,
                confidence=min(proposal.confidence, block.confidence, 0.95),
                extractor="llm",
                evidence=Evidence(
                    doc_id=document.doc_id,
                    page=block.page,
                    bbox=block.bbox,
                    text=block.text,
                    field_key=proposal.field_key,
                ),
            )
        except (ValueError, InvalidOperation):
            result.warnings.append("LLM extraction rejected a field value that cannot be normalized")
            continue
        result.fields.append(extracted)
    return result
