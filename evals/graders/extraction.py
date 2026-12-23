from typing import Any

from evals.artifacts import logical_documents, match_document, truth_fields

from .common import Metric, equal, normalized, ratio, unobserved

NAMES = [
    "classification_accuracy",
    "digital_field_accuracy",
    "scanned_field_accuracy",
    "reference_hit_rate",
    "rejection_correction_rate",
]


def grade(state: dict[str, Any] | None, artifacts: dict[str, Any]) -> dict[str, Metric]:
    if state is None or state.get("documents") is None or state.get("fields") is None:
        return unobserved(NAMES, "缺少分类/字段观测")
    expected_docs = logical_documents(artifacts["manifest"])
    expected_fields = truth_fields(artifacts["facts"])
    actual_fields = {(field["doc_id"], field["key"]): field for field in state["fields"]}
    totals = {"digital": 0, "scanned": 0}
    correct = dict.fromkeys(totals, 0)
    hits = trials = classification = 0
    for expected in expected_docs:
        doc = match_document(expected, state["documents"])
        classification += bool(
            doc
            and doc.get("doc_type") == expected["doc_type"]
            and doc.get("version_label", "unknown") == expected["version_label"]
        )
        for key, target in expected_fields.get(expected["doc_id"], {}).items():
            entries = [
                entry
                for field, locations in artifacts["render_log"].get(expected["file_name"], {}).items()
                if field == key or field.startswith(key + ".")
                for entry in locations
                if entry.get("doc_id", expected["doc_id"]) == expected["doc_id"]
            ]
            # Per-field source based on its rendered page, not whole mixed PDF.
            source = (
                "scanned" if any(entry["page"] in expected.get("scanned_pages", []) for entry in entries) else "digital"
            )
            totals[source] += 1
            actual = actual_fields.get((doc["doc_id"], key)) if doc else None
            if actual is not None and equal(actual.get("value"), target["expected"], target["type"]):
                correct[source] += 1
            if entries:
                trials += 1
                citations = list((actual or {}).get("line_evidence", {}).values())
                if not citations and actual is not None and actual.get("evidence"):
                    citations = [actual["evidence"]]
                hits += any(
                    citation.get("page") == entry["page"]
                    and normalized(entry["line_text"]) in normalized(citation.get("text", ""))
                    for citation in citations
                    for entry in entries
                )
    submissions = state.get("field_submissions")
    rejected = {(item["doc_id"], item["key"]) for item in submissions or [] if not item["accepted"]}
    fixed = 0
    for rejected_key in rejected:
        latest_rejection = max(
            int(item.get("id", 0))
            for item in submissions or []
            if (item["doc_id"], item["key"]) == rejected_key and not item["accepted"]
        )
        later_accept = any(
            (item["doc_id"], item["key"]) == rejected_key
            and item["accepted"]
            and int(item.get("id", 0)) > latest_rejection
            for item in submissions or []
        )
        fixed += bool(
            later_accept
            and rejected_key in actual_fields
            and (actual_fields[rejected_key].get("value") is not None or actual_fields[rejected_key].get("note"))
        )
    return {
        "classification_accuracy": ratio(classification, len(expected_docs)),
        "digital_field_accuracy": ratio(correct["digital"], totals["digital"]),
        "scanned_field_accuracy": ratio(correct["scanned"], totals["scanned"]),
        "reference_hit_rate": ratio(hits, trials),
        "rejection_correction_rate": ratio(fixed, len(rejected), "没有拒收样本")
        if submissions is not None
        else unobserved(["x"], "没有字段提交审计")["x"],
    }


def submission_acceptance(state: dict[str, Any] | None, manifest: dict[str, Any]) -> dict[str, Metric]:
    """Receipt-based rates; a label match is never counted as a submission."""
    import json
    import re
    from pathlib import Path

    from .common import metric

    names = ["field_acceptance_rate", "scanned_field_acceptance_rate", "unlocated_field_submissions"]
    if state is None or state.get("field_submissions") is None:
        return unobserved(names, "没有实际fields_submit接收/拒收记录")
    documents = {doc["doc_id"]: doc for doc in state.get("documents") or []}
    files = {item["file"]: item for item in manifest.get("files", [])}
    all_rows = state["field_submissions"]
    scanned, unknown = [], 0
    for receipt in all_rows:
        document = documents.get(receipt["doc_id"], {})
        entry = files.get(Path(document.get("file_name", "")).name)
        if entry is None:
            unknown += 1
            continue
        raw = json.loads(receipt["input_json"])
        refs = raw.get("refs", []) if isinstance(raw, dict) else []
        refs = refs if isinstance(refs, list) else []
        source_pages = {
            int(match.group(1))
            for ref in refs
            if isinstance(ref, str)
            for match in [re.search(r":L(\d+)\.", ref)]
            if match
        }
        scan_pages = set(entry.get("scanned_pages", []))
        if source_pages:
            if source_pages & scan_pages:
                scanned.append(receipt)
        elif scan_pages == set(range(1, entry["pages"] + 1)):
            scanned.append(receipt)
        elif scan_pages:
            unknown += 1
    return {
        "field_acceptance_rate": ratio(sum(bool(r["accepted"]) for r in all_rows), len(all_rows), "没有真实字段提交"),
        "scanned_field_acceptance_rate": ratio(
            sum(bool(r["accepted"]) for r in scanned), len(scanned), "没有可定位到扫描页的真实字段提交"
        ),
        "unlocated_field_submissions": metric(unknown),
    }
