"""Persistent observed token deltas, separate from the per-run hard SDK limit."""

from __future__ import annotations

import json


class DailyTokens:
    def __init__(self, path, threshold):
        self.path, self.threshold = path, threshold
        self.data = json.loads(path.read_text()) if path.is_file() else {"runs": {}, "days": {}}

    def view(self, day):
        row = self.data["days"].get(day, {})
        used = row.get("tokens_in", 0) + row.get("tokens_out", 0)
        origins = set(row.get("origins", []))
        return {
            "date": day,
            "timezone": "UTC",
            "used_tokens": used,
            "tokens_in": row.get("tokens_in", 0),
            "tokens_out": row.get("tokens_out", 0),
            "budget_tokens": self.threshold,
            "unmeasured_runs": len(row.get("unmeasured", [])),
            "status": "not_configured" if self.threshold is None else "warning" if used >= self.threshold else "ok",
            "usage_origin": next(iter(origins)) if len(origins) == 1 else "mixed" if origins else "none",
            "limitation": (
                "仅统计本服务已观测的入库用量，按UTC观测日累计；"
                "不推算未知用量或金额费用。告警不代替单次硬上限。"
            ),
        }

    def observe(self, summary, day):
        from .manager import write_json

        key = summary["id"]
        previous = self.data["runs"].get(key, {"tokens_in": 0, "tokens_out": 0})
        counts = {
            name: max(previous[name], max(0, int(summary.get(name, 0))))
            for name in ("tokens_in", "tokens_out")
        }
        delta = {name: counts[name] - previous[name] for name in counts}
        unknown = summary.get("model_executed", False) and not sum(counts.values())
        if not sum(delta.values()) and unknown == previous.get("unknown", False):
            return False
        self.data["runs"][key] = {**counts, "unknown": unknown}
        row = self.data["days"].setdefault(day, {"tokens_in": 0, "tokens_out": 0, "origins": [], "alerted": False})
        if unknown and key not in row.setdefault("unmeasured", []):
            row["unmeasured"].append(key)
        for name, value in delta.items():
            row[name] += value
        origin = summary["execution"]
        if origin not in row["origins"]:
            row["origins"].append(origin)
        warn = self.view(day)["status"] == "warning" and not row["alerted"]
        row["alerted"] = row["alerted"] or warn
        write_json(self.path, self.data)
        return warn
