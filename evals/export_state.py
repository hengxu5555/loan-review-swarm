"""Consistent, read-only SQLite export without opening a Repository or running migrations."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from evals.artifacts import require_development_path


def export_state(db_path: Path, case_id: str, out_path: Path | None = None) -> dict[str, Any]:
    path = require_development_path(db_path)
    if not path.is_file():
        raise FileNotFoundError("评测状态库不存在；不会创建空库")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "cases" not in tables:
            raise ValueError("不是审核状态库")
        row = connection.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if row is None:
            raise KeyError("导出案件不存在")

        def rows(table: str, *, payload: bool = False) -> list[dict[str, Any]] | None:
            if table not in tables:
                return None
            values = [
                dict(value) for value in connection.execute(f'SELECT * FROM "{table}" WHERE case_id=?', (case_id,))
            ]
            values.sort(key=lambda value: json.dumps(value, sort_keys=True, default=str))
            return [json.loads(value["payload"]) for value in values] if payload else values

        history = rows("findings", payload=True)
        superseded = {item["supersedes"] for item in history or [] if item.get("supersedes")}
        facts = json.loads(row["facts_json"])
        runs = rows("runs")
        # Explicit column selection excludes capability/nonce tables entirely.
        exported_runs = [
            {key: value for key, value in run.items() if key not in {"policy_snapshot"}} for run in runs or []
        ]
        decisions = rows("human_decisions", payload=True)
        decision_ids = {item["decision_id"] for item in decisions or []}
        policy_heads = {}
        if "policies" in tables:
            for value in connection.execute("SELECT payload FROM policies ORDER BY policy_id,version"):
                policy = json.loads(value["payload"])
                policy_heads[policy["policy_id"]] = policy
        policies = [
            policy
            for policy in policy_heads.values()
            if decision_ids.intersection(policy.get("source_decision_ids", []))
        ]
        state = {
            "schema": "loanreview-final-state-v2",
            "case_id": case_id,
            "status": row["status"],
            "source_dir": row["source_dir"],
            "documents": rows("documents", payload=True),
            "fields": rows("agent_field_values", payload=True),
            "field_submissions": rows("field_submissions"),
            "classifications": rows("agent_doc_classifications"),
            "conditions": facts.get("approval_conditions", []),
            "facts": facts,
            "finding_history": history,
            "findings": [item for item in history or [] if item["finding_id"] not in superseded]
            if history is not None
            else None,
            "decisions": decisions,
            "policies": policies,
            "pending": [item for item in rows("human_queue") or [] if item.get("resolved_by") is None],
            "human_queue": rows("human_queue"),
            "policy_hits": rows("policy_hits"),
            "report": json.loads(row["report_json"]) if row["report_json"] else None,
            "audits": rows("agent_tool_calls"),
            "runs": exported_runs,
            "policy_versions": [json.loads(run["policy_snapshot"]) for run in runs or []],
        }
    if out_path is not None:
        target = require_development_path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return state
