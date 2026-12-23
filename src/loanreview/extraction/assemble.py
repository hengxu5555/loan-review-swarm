"""Project extracted scalar paths into the CaseFacts contract."""

from __future__ import annotations

import re
from datetime import date

from loanreview.schemas.common import DocType
from loanreview.schemas.document import Document, ExtractedField
from loanreview.schemas.facts import CaseFacts

_SINGLE = {
    DocType.CREDIT_APPROVAL: "approval",
    DocType.DRAWDOWN_APPLICATION: "drawdown",
    DocType.ENTRUSTED_PAYMENT_APPLICATION: "entrusted_payment",
    DocType.PAYEE_LICENSE: "payee_license",
    DocType.PAYEE_ACCOUNT: "payee_account",
}
_MULTIPLE = {
    DocType.LOAN_CONTRACT: "loan_contracts",
    DocType.GUARANTEE_CONTRACT: "guarantee_contracts",
    DocType.MORTGAGE_CONTRACT: "guarantee_contracts",
    DocType.TRADE_CONTRACT: "trade_contracts",
    DocType.INVOICE: "invoices",
    DocType.BOARD_RESOLUTION: "resolutions",
}


def _put(target: dict, path: list[str], value: dict) -> None:
    head = path[0]
    if len(path) == 1:
        target[head] = value
    elif path[1].isdigit():
        items = target.setdefault(head, [])
        index = int(path[1])
        while len(items) <= index:
            items.append({})
        if len(path) == 2:
            items[index] = value
        else:
            _put(items[index], path[2:], value)
    else:
        _put(target.setdefault(head, {}), path[1:], value)


def assemble_case(
    case_id: str, review_date: date, documents: list[Document], fields: dict[str, list[ExtractedField]]
) -> CaseFacts:
    data: dict = {"case_id": case_id, "review_date": review_date, "documents": documents}
    conditions: list[dict] = []
    for document in documents:
        target = _SINGLE.get(document.doc_type) or _MULTIPLE.get(document.doc_type)
        if target is None:
            continue
        payload: dict = {"doc_id": document.doc_id}
        if document.doc_type == DocType.LOAN_CONTRACT:
            payload["version_label"] = document.version_label
        if document.doc_type in {DocType.GUARANTEE_CONTRACT, DocType.MORTGAGE_CONTRACT}:
            payload["doc_type"] = document.doc_type
        for field in fields.get(document.doc_id, []):
            _put(
                payload,
                field.field_key.split("."),
                {
                    "value": field.value,
                    "evidence": field.evidence,
                    "confidence": field.confidence,
                },
            )
            if document.doc_type == DocType.CREDIT_APPROVAL and field.field_key.startswith("conditions_text."):
                if field.evidence is None or not isinstance(field.value, str):
                    continue
                normalized = re.sub(r"[\s。；;]", "", field.value)
                required = (
                    [DocType.BOARD_RESOLUTION]
                    if re.fullmatch(r"(?:放款前)?(?:须|需|应)?提供(?:股东会|董事会)决议", normalized)
                    else []
                )
                conditions.append(
                    {
                        "cond_id": f"{case_id}:cond:{len(conditions) + 1}",
                        "text": field.value,
                        "category": "documents" if required else "pre_disbursement",
                        "required_doc_types": required,
                        "bound_check_id": "C-DOC-002" if required else None,
                        "evidence": field.evidence,
                        "parse_confidence": min(field.confidence, 1.0 if required else 0.5),
                    }
                )
        if document.doc_type in _SINGLE:
            if target in data:
                raise ValueError(f"multiple {document.doc_type} documents require manual version selection")
            data[target] = payload
        else:
            data.setdefault(target, []).append(payload)
    data["approval_conditions"] = conditions
    return CaseFacts.model_validate(data)
