"""Project authored values into ideal CaseFacts, without running extraction/rules."""

from copy import deepcopy
from datetime import date
from typing import Any

from loanreview.schemas import CaseFacts

TARGETS = {
    "credit_approval": "approval",
    "loan_contract": "loan_contracts",
    "guarantee_contract": "guarantee_contracts",
    "mortgage_contract": "guarantee_contracts",
    "drawdown_application": "drawdown",
    "entrusted_payment_application": "entrusted_payment",
    "trade_contract": "trade_contracts",
    "invoice": "invoices",
    "payee_account": "payee_account",
    "payee_license": "payee_license",
    "board_resolution": "resolutions",
}
LIST_TARGETS = {"loan_contracts", "guarantee_contracts", "trade_contracts", "invoices", "resolutions"}


def put(target: dict, parts: list[str], value: Any) -> None:
    first = parts[0]
    if len(parts) == 1:
        target[first] = value
    elif parts[1].isdigit():
        rows = target.setdefault(first, [])
        index = int(parts[1])
        while len(rows) <= index:
            rows.append({})
        if len(parts) == 2:
            rows[index] = value
        else:
            put(rows[index], parts[2:], value)
    else:
        put(target.setdefault(first, {}), parts[1:], value)


def make_truth(
    case_id: str, documents: list[dict], manifest: dict, render_log: dict, registry: list[dict]
) -> CaseFacts:
    data: dict = {
        "case_id": case_id,
        "review_date": date(2026, 9, 10),
        "documents": [],
        "entrusted_payment_threshold": "500000.00",
        "invoice_registry": registry,
    }
    conditions = []
    for physical in documents:
        file = next(entry for entry in manifest["files"] if entry["doc_id"] == physical["doc_id"])
        for doc in [physical, *physical.get("appended_documents", [])]:
            kind, identifier = doc["doc_type"], doc["doc_id"]
            target = TARGETS[kind]
            data["documents"].append(
                {
                    "doc_id": identifier,
                    "case_id": case_id,
                    "doc_type": kind,
                    "file_name": file["file"],
                    "sha256": file["sha256"],
                    "pages": file["pages"],
                    "source": "scanned"
                    if len(file["scanned_pages"]) == file["pages"]
                    else "mixed"
                    if file["scanned_pages"]
                    else "digital",
                    "version_label": doc["version_label"],
                }
            )
            if doc is not physical:
                segment = next(item for item in file["appended_docs"] if item["doc_id"] == identifier)
                data["documents"][-1].update(
                    source_doc_id=physical["doc_id"],
                    source_pages=list(range(segment["page_start"], segment["page_end"] + 1)),
                    source_order=1 + sum(item.get("source_doc_id") is not None for item in data["documents"][:-1]),
                )
            payload: dict = {"doc_id": identifier}
            if kind == "loan_contract":
                payload["version_label"] = doc["version_label"]
            if kind in {"guarantee_contract", "mortgage_contract"}:
                payload["doc_type"] = kind
            for key, value in doc["fields"].items():
                put(payload, key.split("."), {"value": value, "confidence": 1.0, "evidence": None})
                if key.startswith("conditions_text."):
                    entry = next(item for item in render_log[file["file"]][key] if item["doc_id"] == identifier)
                    is_resolution = "决议" in value
                    conditions.append(
                        {
                            "cond_id": f"{case_id}:cond:{len(conditions) + 1}",
                            "text": value,
                            "category": "documents" if is_resolution else "guarantee",
                            "required_doc_types": ["board_resolution"] if is_resolution else [],
                            "bound_check_id": "C-DOC-002" if is_resolution else None,
                            "evidence": {
                                "doc_id": identifier,
                                "page": entry["page"],
                                "text": entry["line_text"],
                                "field_key": key,
                            },
                            "parse_confidence": 1.0,
                        }
                    )
            if kind in {"loan_contract", "guarantee_contract", "mortgage_contract", "trade_contract"}:
                payload["seals"] = {
                    key: {"value": doc.get("seal", True) if key == "borrower_seal" else True, "confidence": 1.0}
                    for key in ("borrower_seal", "legal_rep_signature", "counterparty_seal")
                }
            if target in LIST_TARGETS:
                data.setdefault(target, []).append(payload)
            else:
                data[target] = payload
    data["approval_conditions"] = conditions
    return CaseFacts.model_validate(data)


def truth_fields(facts: dict | CaseFacts) -> dict[str, dict[str, Any]]:
    """Evaluator-only scalar path map. Business runtime must not import this helper."""
    data = facts.model_dump(mode="json") if isinstance(facts, CaseFacts) else deepcopy(facts)
    result: dict[str, dict[str, Any]] = {}

    def walk(value: Any, path: str, out: dict) -> None:
        if isinstance(value, dict) and "value" in value:
            out[path] = value["value"]
        elif isinstance(value, dict):
            for key, child in value.items():
                walk(child, f"{path}.{key}" if path else key, out)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, f"{path}.{index}", out)

    for target in set(TARGETS.values()):
        values = data.get(target) or []
        for value in values if isinstance(values, list) else [values]:
            output: dict = {}
            walk(value, "", output)
            result[value["doc_id"]] = output
    return result
