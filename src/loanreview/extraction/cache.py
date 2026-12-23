"""Cache parsed rule fields by source hash, schema version and extractor version."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from loanreview.schemas.document import Document, ExtractedField, TextBlock

from .rule_extractor import extract_fields, load_spec


def extract_cached(document: Document, blocks: list[TextBlock], cache_dir: str | Path) -> list[ExtractedField]:
    spec = load_spec(document.doc_type.value)
    spec_hash = sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
    block_data = [
        {key: value for key, value in block.model_dump(mode="json").items() if key not in {"doc_id", "block_id"}}
        for block in blocks
    ]
    block_hash = sha256(json.dumps(block_data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    key = sha256(f"{document.sha256}:{document.doc_type}:{spec_hash}:{block_hash}:rules-v3".encode()).hexdigest()
    target = Path(cache_dir) / f"{key}.json"
    if target.exists():
        records = json.loads(target.read_text())
        for item in records:
            item["doc_id"] = document.doc_id
            if item["evidence"] is not None:
                item["evidence"]["doc_id"] = document.doc_id
            if item["value_type"] == "decimal":
                item["value"] = Decimal(item["value"])
            elif item["value_type"] == "date":
                item["value"] = date.fromisoformat(item["value"])
        return [ExtractedField.model_validate(item) for item in records]
    fields = extract_fields(document, blocks)
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=target.parent, suffix=".tmp", delete=False) as stream:
        stream.write(json.dumps([field.model_dump(mode="json") for field in fields], ensure_ascii=False))
        temporary = Path(stream.name)
    temporary.replace(target)
    return fields
