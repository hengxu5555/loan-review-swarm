from pathlib import Path
from typing import Any

from .common import Metric, ratio, unobserved


def grade(state: dict[str, Any] | None, truth: dict[str, Any]) -> dict[str, Metric]:
    if state is None or state.get("findings") is None:
        return unobserved(["evidence_page_hit_rate"], "缺少结论观测")
    trials = [item for item in truth.get("expected_findings", []) if item["status"] == "fail" and item.get("page")]
    docs = {doc["doc_id"]: doc for doc in state.get("documents") or []}
    hits = 0
    for item in trials:
        findings = [
            f
            for f in state["findings"]
            if f["check_id"] == item["check_id"]
            and f["status"] in {"fail", "needs_human"}
            and (item.get("subject_key") is None or item["subject_key"] == f.get("subject_key", "case"))
        ]
        hits += any(
            e.get("page") == item["page"]
            and (item.get("doc_type") is None or docs.get(e.get("doc_id"), {}).get("doc_type") == item["doc_type"])
            and (
                item.get("file") is None
                or Path(docs.get(e.get("doc_id"), {}).get("file_name", "")).name == Path(item["file"]).name
            )
            for f in findings
            for e in f.get("evidence", [])
        )
    return {"evidence_page_hit_rate": ratio(hits, len(trials), "缺少带答案页码的不符项")}
