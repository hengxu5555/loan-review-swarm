"""Read-only team/flow comparison; no implicit rerun and no mock substitution."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from loguru import logger

from .artifacts import load_json, require_development_path
from .graders.common import metric
from .report import summarize, write_report

COMPARABLE = (
    "verdict_accuracy",
    "check_recall",
    "check_precision",
    "blocker_false_releases",
    "tokens_in",
    "tokens_out",
    "latency_s",
    "tool_error_rate",
    "unauthorized_calls",
    "unauthorized_decisions",
    "protocol_compliance",
)


def compare_orchestration(team: dict[str, Any], flow: dict[str, Any]) -> dict[str, Any]:
    if team.get("scope") != "team-v2" or flow.get("scope") != "flow-v2" or team.get("split") != flow.get("split"):
        raise ValueError("须比较同split的team-v2与flow-v2报告")
    if team.get("provenance", {}).get("dataset_seeds") != flow.get("provenance", {}).get("dataset_seeds"):
        raise ValueError("数据种子不同，不能作为同材料编排对照")
    indexed = [{(row["case_id"], row.get("repeat", 1)): row for row in report["cases"]} for report in (team, flow)]
    rows = []
    for key in sorted(set(indexed[0]) | set(indexed[1])):
        pair = [values.get(key) for values in indexed]
        real = team.get("execution") == flow.get("execution") == "actual_sdk" and all(
            row and row["run"].get("model_executed") and row["run"].get("status") in {"completed", "awaiting_human"}
            for row in pair
        )
        metrics = {}
        for name in COMPARABLE:
            values = [row.get("metrics", {}).get(name, {}).get("value") if row else None for row in pair]
            for mode, value in zip(("team", "flow"), values, strict=True):
                metrics[f"{mode}.{name}"] = metric(value if real else None, reason="两种编排尚未完成真实对照运行")
            metrics[f"flow_minus_team.{name}"] = metric(
                float(values[1]) - float(values[0])
                if real and values[0] is not None and values[1] is not None
                else None,
                reason="缺少双方对应的可信指标",
            )
        rows.append(
            {
                "case_id": key[0],
                "repeat": key[1],
                "run": {"status": "completed" if real else "not_run"},
                "metrics": metrics,
            }
        )
    complete = bool(rows) and all(row["run"]["status"] == "completed" for row in rows)
    return {
        "schema": "loanreview-evaluation-v2",
        "scope": "orchestration-comparison-v2",
        "split": team["split"],
        "execution": "actual_sdk" if complete else "not_run",
        "provenance": {"team": team["provenance"], "flow": flow["provenance"]},
        "cases": rows,
        "summary": summarize(rows),
        "limitations": [
            "只比较同材料、同重复编号的实际运行；缺任一真实运行时差值保持未观测。",
            "不同模型/技能版本仍在来源中完整展示，不将相关性声称为编排的因果效果。",
        ],
        "gate": {
            "passed": complete,
            "exit_code": 0 if complete else 2,
            "failures": [],
            "unobserved": [] if complete else ["缺少完整真实team/flow运行对照"],
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="已有真实团队与工作流报告的只读编排对照")
    parser.add_argument("--team-report", type=Path, required=True)
    parser.add_argument("--flow-report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = compare_orchestration(load_json(args.team_report), load_json(args.flow_report))
    path = write_report(report, require_development_path(args.output))
    logger.info("编排对照报告：{}", path)
    return int(report["gate"]["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
