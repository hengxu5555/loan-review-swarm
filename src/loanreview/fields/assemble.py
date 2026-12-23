import hashlib
import json
from datetime import date
from decimal import Decimal

from loanreview.extraction.assemble import assemble_case
from loanreview.schemas import CaseFacts, Document, Evidence, ExtractedField

from .spec import load_spec


def build_facts(
    case_id: str, review_date: date, documents: list[Document], values: list[dict]
) -> tuple[CaseFacts, str]:
    fields: dict[str, list[ExtractedField]] = {}
    types = {
        doc.doc_id: {spec.key: spec.type for spec in load_spec(doc.doc_type.value)}
        for doc in documents
        if doc.doc_type.value != "other"
    }
    for item in values:
        doc_id, key, value = item["doc_id"], item["key"], item["value"]
        evidence = Evidence.model_validate(item["evidence"]) if item.get("evidence") else None
        kind = "bool" if key.startswith("seals.") else types.get(doc_id, {}).get(key)
        if kind is None:
            continue
        if kind == "list":
            for index, row in enumerate(value or []):
                for subkey, subkind in (("name", "str"), ("amount_with_tax", "decimal")):
                    row_refs = row.get("refs", [])
                    if subkind == "decimal":
                        row_refs = list(reversed(row_refs))
                    row_evidence = next(
                        (
                            item.get("line_evidence", {}).get(ref)
                            for ref in row_refs
                            if item.get("line_evidence", {}).get(ref)
                        ),
                        None,
                    )
                    item_evidence = Evidence.model_validate(row_evidence) if row_evidence else evidence
                    if item_evidence:
                        item_evidence = item_evidence.model_copy(update={"field_key": f"items.{index}.{subkey}"})
                    fields.setdefault(doc_id, []).append(
                        ExtractedField(
                            doc_id=doc_id,
                            field_key=f"items.{index}.{subkey}",
                            value=Decimal(row[subkey]) if subkind == "decimal" else row[subkey],
                            value_type=subkind,
                            evidence=item_evidence,
                            confidence=item["confidence"],
                            extractor="manual",
                        )
                    )
            continue
        mapped = {
            "text": "str",
            "org": "str",
            "amount": "decimal",
            "rate": "decimal",
            "months": "int",
            "date": "date",
            "bool": "bool",
        }[kind]
        if value is not None:
            value = Decimal(value) if mapped == "decimal" else date.fromisoformat(value) if mapped == "date" else value
        fields.setdefault(doc_id, []).append(
            ExtractedField(
                doc_id=doc_id,
                field_key=key,
                value=value,
                value_type=mapped if value is not None else "null",
                evidence=evidence,
                confidence=item["confidence"],
                extractor="vision" if key.startswith("seals.") else "manual",
            )
        )
    facts = assemble_case(case_id, review_date, documents, fields)
    payload = json.dumps(facts.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return facts, hashlib.sha256(payload.encode()).hexdigest()
