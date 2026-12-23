"""Evaluation-only truth loading. Never imported by document or model execution."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loanreview.fields.spec import load_spec
from loanreview.schemas.evaluation import GroundTruthV2

ROOT = Path(__file__).resolve().parents[1]


def require_development_path(path: Path) -> Path:
    resolved = path.expanduser().resolve()
    if "test" in resolved.parts:
        raise ValueError("封存集不可用于本地开发评测")
    return resolved


def load_json(path: Path) -> Any:
    return json.loads(require_development_path(path).read_text(encoding="utf-8"))


def load_artifacts(case_dir: Path) -> dict[str, Any]:
    root = require_development_path(case_dir)
    truth = GroundTruthV2.model_validate(load_json(root / "ground_truth.json")).model_dump(mode="json")
    if truth.get("split") not in {"dev", "evolution"}:
        raise ValueError("只允许 dev/evolution 真值")
    return {
        "truth": truth,
        "facts": load_json(root / "facts_truth.json"),
        "manifest": load_json(root / "manifest.json"),
        "render_log": load_json(root / "render_log.json"),
    }


def logical_documents(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    docs = []
    for entry in manifest.get("files", []):
        docs.append({**entry, "file_name": entry["file"], "version_label": entry.get("version", "unknown")})
        for appended in entry.get("appended_docs", []):
            docs.append(
                {**entry, **appended, "file_name": entry["file"], "version_label": appended.get("version", "unknown")}
            )
    return docs


def match_document(expected: dict[str, Any], actual: list[dict[str, Any]]) -> dict[str, Any] | None:
    exact = [doc for doc in actual if doc.get("doc_id") == expected.get("doc_id")]
    if len(exact) == 1:
        return exact[0]
    matches = [
        doc
        for doc in actual
        if Path(doc.get("file_name", "")).name == Path(expected["file_name"]).name
        and doc.get("doc_type") == expected.get("doc_type")
        and doc.get("version_label", "unknown") == expected.get("version_label", "unknown")
    ]
    return matches[0] if len(matches) == 1 else None


def truth_fields(facts: dict[str, Any]) -> dict[str, dict[str, Any]]:
    by_doc: dict[str, dict[str, Any]] = {}
    for name, value in facts.items():
        if name in {"documents", "approval_conditions", "invoice_registry"}:
            continue
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, dict) and "doc_id" in item:
                by_doc[item["doc_id"]] = item
    result = {}
    for document in facts.get("documents", []):
        item = by_doc.get(document["doc_id"], {})
        fields = {}
        try:
            specs = load_spec(document["doc_type"])
        except ValueError:
            specs = []
        for spec in specs:
            value = item.get(spec.key)
            if value is None and spec.key in item.get("seals", {}):
                value = item["seals"][spec.key]
            # Optional absent keys are not extraction targets; explicit unknown
            # values are, and must be submitted with a reason.
            if value is not None:
                fields[spec.key] = {"expected": value, "type": spec.type, "required": spec.required}
        result[document["doc_id"]] = fields
    return result
