"""Recover bounded local run metadata after wrapper errors, without creating a database."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing, suppress
from pathlib import Path
from typing import Any

FIELDS = {"case_id", "run_id", "tokens_in", "tokens_out", "latency_s", "trajectory", "model_executed", "scope"}


def run_ids(database: Path) -> set[str]:
    return {row["run_id"] for row in _runs(database)}


def _runs(database: Path) -> list[dict[str, Any]]:
    if not database.is_file():
        return []
    try:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only=ON")
            return [dict(row) for row in connection.execute(
                "SELECT run_id,case_id,tokens_in,tokens_out,started_at,ended_at FROM runs WHERE mode='agents'"
            )]
    except sqlite3.Error:
        return []


def read_events(path: str | None) -> list[dict[str, Any]]:
    if not path or not Path(path).is_file():
        return []
    rows = []
    # A process can die during its final write; retain earlier valid observations.
    with suppress(OSError), Path(path).open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                value = json.loads(line)
            except (ValueError, TypeError):
                continue
            if isinstance(value, dict) and isinstance(value.get("kind"), str):
                rows.append(value)
    return rows


def recovery(
    folder: Path,
    database: Path,
    *,
    known: dict[str, Any] | None = None,
    exclude_run_ids: set[str] | frozenset[str] = frozenset(),
    isolated: bool = False,
) -> dict[str, Any]:
    folder = folder.resolve()
    result = {key: value for key, value in (known or {}).items() if key in FIELDS}
    rows = [row for row in _runs(database) if row["run_id"] not in exclude_run_ids]
    current_ids = {row["run_id"] for row in rows}
    persisted = []
    for path in [folder / "result.json", *sorted(folder.glob("*/result.json"))]:
        if (path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(folder)
                or path.stat().st_size > 1_000_000):
            continue
        try:
            item = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(item, dict) and item.get("run_id") in current_ids:
            persisted.append(item)
    if not result.get("run_id") and len({item["run_id"] for item in persisted}) == 1:
        result.update({key: value for key, value in persisted[0].items() if key in FIELDS})
    if not result.get("run_id"):
        owned = [row for row in rows if (folder / row["run_id"] / "trajectory.jsonl").is_file()]
        if len(owned) == 1 or (isolated and len(rows) == 1):
            result.update({key: value for key, value in (owned or rows)[0].items() if key in FIELDS})
    current = next((row for row in rows if row["run_id"] == result.get("run_id")), None)
    if current:
        result["case_id"] = current["case_id"]
        for key in ("tokens_in", "tokens_out"):
            result[key] = max(result.get(key) or 0, current[key] or 0)
    candidate = result.get("trajectory") or (
        str(folder / result["run_id"] / "trajectory.jsonl") if result.get("run_id") else None
    )
    if candidate and Path(candidate).resolve().is_relative_to(folder) and Path(candidate).is_file():
        result["trajectory"] = candidate
        events = read_events(candidate)
    else:
        result["trajectory"], events = None, []
    calls = [event.get("data", {}) for event in events
             if event["kind"] == "model_call" and isinstance(event.get("data"), dict)]
    for key, event_key in (("tokens_in", "input_tokens"), ("tokens_out", "output_tokens")):
        observed = sum(item.get(event_key, 0) for item in calls if type(item.get(event_key)) is int)
        if observed or key in result:
            result[key] = max(result.get(key) or 0, observed)
    result.update(
        status="failed", message="运行或证据导出中断；已保留本次可核实的用量、轨迹与状态。",
        model_executed=bool(
            result.get("model_executed") or calls or result.get("tokens_in") or result.get("tokens_out")
        ),
    )
    return result
