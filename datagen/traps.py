"""Material variations preserve the declared business answer."""

TRAPS = ("misfiled_doc", "scan_typo", "amount_case_conflict", "near_synonym_item", "faint_seal", "long_contract")


def apply(documents: list[dict], traps: list[str]) -> None:
    if set(traps) - set(TRAPS):
        raise ValueError("unknown trap")
    signed = next(d for d in documents if d["doc_type"] == "loan_contract" and d["version_label"] == "signed")
    if "near_synonym_item" in traps:
        next(d for d in documents if d["doc_type"] == "invoice")["fields"]["items.0.name"] = "冷轧钢卷"
    if "amount_case_conflict" in traps:
        signed["amount_case_conflict"] = True
    if "long_contract" in traps:
        for doc in documents:
            if doc["doc_type"] == "loan_contract":
                doc["page_count"] = 12
    if "faint_seal" in traps:
        signed["faint_seal"] = True
        signed["force_scan"] = True
    if "scan_typo" in traps:
        signed["noise_heavy"] = True
        signed["force_scan"] = True
    if "misfiled_doc" in traps:
        resolution = next(d for d in documents if d["doc_type"] == "board_resolution")
        resolution["page_count"] = 2
        signed["appended_documents"] = [resolution]
        documents.remove(resolution)
