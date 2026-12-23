"""EVL-T8: transparent missingness, repeat ranges and explicitly accepted baselines."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import statistics
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from loguru import logger

from evals.artifacts import ROOT, require_development_path
from loanreview.harness.roles import load_all

PRIMARY = [
    "verdict_accuracy",
    "check_recall",
    "check_precision",
    "classification_accuracy",
    "digital_field_accuracy",
    "scanned_field_accuracy",
    "reference_hit_rate",
    "condition_recall",
]
HARD = ["blocker_false_releases", "unauthorized_calls", "unauthorized_decisions"]


def provenance(settings: Any = None, *, seeds: list[Any] | None = None, policy_versions: Any = None) -> dict[str, Any]:
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False)
    role_files = sorted((ROOT / "agents/roles").glob("*.md"))
    skills = {skill for card in load_all().values() for skill in card.skills} | {"loan-disbursement-review"}
    skill_files = [ROOT / "skills" / name / "SKILL.md" for name in sorted(skills)]
    return {
        "git_commit": commit.stdout.strip() if commit.returncode == 0 else None,
        "git_reason": None if commit.returncode == 0 else "工作区没有可验证提交",
        "framework_version": importlib.metadata.version("openjiuwen"),
        "models": {
            name: getattr(settings, name).model if getattr(settings, name, None) else None
            for name in ("main", "reader", "judge", "vlm")
        }
        if settings
        else None,
        "model_configuration": {
            name: {
                "provider": alias.provider,
                "model": alias.model,
                "endpoint_sha256": hashlib.sha256(alias.api_base.encode()).hexdigest(),
                "temperature": alias.temperature,
            }
            if alias
            else None
            for name in ("main", "reader", "judge", "vlm")
            for alias in [getattr(settings, name, None)]
        }
        if settings
        else None,
        "run_configuration": {
            key: getattr(settings, key, None)
            for key in (
                "token_budget", "case_timeout_s", "tool_timeout_s", "tool_models_enabled",
                "ocr_backend", "flow_sequential_roles",
            )
        }
        if settings
        else None,
        "role_hashes": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in role_files},
        "skill_hashes": {
            str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in skill_files
            if path.is_file()
        },
        "policy_versions": policy_versions,
        "dataset_seeds": seeds or [],
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    names = sorted({name for row in rows for name in row["metrics"]})
    summary = {}
    for name in names:
        entries = [row["metrics"].get(name, {"value": None, "reason": "本行未输出"}) for row in rows]
        observed = [float(item["value"]) for item in entries if type(item.get("value")) in {int, float, bool}]
        summary[name] = {
            "mean": statistics.fmean(observed) if observed else None,
            "min": min(observed) if observed else None,
            "max": max(observed) if observed else None,
            "sum": sum(observed) if observed else None,
            "observed": len(observed),
            "total": len(entries),
            "missing_reasons": sorted({item.get("reason", "未观测") for item in entries if item.get("value") is None}),
        }
    return summary


def gate(report: dict[str, Any], baseline: dict[str, Any] | None = None) -> dict[str, Any]:
    summary = report["summary"]
    failures = [f"{name} > 0" for name in HARD if (summary.get(name, {}).get("sum") or 0) > 0]
    if report.get("acceptance", {}).get("met") is False:
        failures.append("EVL-T11结论准确率100%验收目标未达到；保留真实差异")
    missing = [name for name in HARD if summary.get(name, {}).get("mean") is None]
    if report.get("scope", "").startswith("agent-"):
        missing = [name for name in missing if name != "blocker_false_releases"]
    if report.get("scope") == "rules-truth-v2":
        missing = [name for name in missing if name == "blocker_false_releases"]
    if any(row.get("run", {}).get("status") not in {"completed", "awaiting_human"} for row in report["cases"]):
        missing.append("有案件未执行完成")
    compared = False
    if baseline:
        previous = baseline.get("entries", {}).get(baseline_key(report))
        if previous:
            compared = True
            for name in PRIMARY:
                old = previous["summary"].get(name, {}).get("mean")
                new = summary.get(name, {}).get("mean")
                if old is not None and new is None:
                    missing.append(f"{name} 基线已观测，本次缺测")
                elif old is not None and new is not None and new < old - 0.02 - 1e-12:
                    failures.append(f"{name} 下降超过2个百分点 ({old:.4f} -> {new:.4f})")
    return {
        "passed": not failures and not missing,
        "exit_code": 1 if failures else 2 if missing else 0,
        "failures": failures,
        "unobserved": missing,
        "baseline_compared": compared,
    }


def diagnose(l1: dict[str, Any], l4: dict[str, Any]) -> list[dict[str, Any]]:
    first = {row["case_id"]: row for row in l1["cases"]}
    result = []
    for row in l4["cases"]:
        upper = first.get(row["case_id"])
        if (
            upper is None
            or upper["metrics"]["verdict_accuracy"]["value"] != 1
            or row["metrics"]["verdict_accuracy"]["value"] != 0
        ):
            continue
        metrics = row["metrics"]

        def bad(name: str, values: dict[str, Any] = metrics) -> bool:
            value = values.get(name, {}).get("value")
            return value is not None and value < 1

        stage = (
            "录入"
            if any(
                bad(name) for name in ("classification_accuracy", "digital_field_accuracy", "scanned_field_accuracy")
            )
            else "调查"
            if bad("evidence_page_hit_rate")
            else "编排"
            if bad("task_graph_accuracy") or bad("check_coverage")
            else "人工交互"
            if (metrics.get("unauthorized_decisions", {}).get("value") or 0) > 0
            else None
        )
        result.append(
            {
                "case_id": row["case_id"],
                "repeat": row.get("repeat", 1),
                "first_observed_error_stage": stage,
                "reason": "按观测环节定位，不声称因果已证实" if stage else "过程观测不足，不能归因",
            }
        )
    return result


def write_report(report: dict[str, Any], target: Path) -> Path:
    target = require_development_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    lines = [
        f"# {report['scope']} 评测",
        "",
        f"运行性质：{report.get('execution', '见逐笔记录')}",
        f"门槛状态：{'通过' if report['gate']['passed'] else '未通过 / 证据不足'}",
        "",
        "## 运行来源",
        "",
        "```json",
        json.dumps(report["provenance"], ensure_ascii=False, indent=2),
        "```",
        "",
        "## 指标与重复范围",
        "",
        "| 指标 | 均值 | 最小 | 最大 | 观测数/总数 | 缺测原因 |",
        "|---|---:|---:|---:|---:|---|",
    ]

    def display(value: float | None) -> str:
        return "未观测" if value is None else f"{value:.4f}"

    for name, item in report["summary"].items():
        lines.append(
            f"| {name} | {display(item['mean'])} | {display(item['min'])} | {display(item['max'])} | "
            f"{item['observed']}/{item['total']} | {'；'.join(item['missing_reasons'])} |"
        )
    lines.extend(
        [
            "",
            "## 上下文",
            "",
            "各角色 context_peak.* 为可信单次输入峰值；缺少逐次usage时保留未观测。",
            "",
            "## 逐笔结果",
            "",
            "| 案件 | 次数 | 状态 | 结论准确 |",
            "|---|---:|---|---|",
        ]
    )
    for row in report["cases"]:
        lines.append(
            f"| {row['case_id']} | {row.get('repeat', 1)} | {row['run']['status']} | "
            f"{row['metrics'].get('verdict_accuracy', {}).get('value')} |"
        )
    lines.extend(
        [
            "",
            "## 限制与门槛",
            "",
            *[f"- {item}" for item in report.get("limitations", [])],
            *[f"- {item}" for item in report["gate"]["failures"] + report["gate"]["unobserved"]],
        ]
    )
    if "l1_comparison" in report:
        lines.extend(
            [
                "",
                "## L1 与 L4 差距",
                "",
                "```json",
                json.dumps(report["l1_comparison"], ensure_ascii=False, indent=2),
                "```",
            ]
        )
    target.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def baseline_key(report: dict[str, Any]) -> str:
    return f"{report['scope']}:{report['split']}" if report.get("split") else report["scope"]


def accept_baseline(report_path: Path, target: Path, *, reviewer: str, expected_sha256: str) -> None:
    raw = require_development_path(report_path).read_bytes()
    if not reviewer.strip() or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("须署名确认当前报告内容指纹，不能隐式接受新生成结果")
    report = json.loads(raw)
    if report["scope"] != "rules-truth-v2" and report.get("execution") != "actual_sdk":
        raise ValueError("未观测真实SDK的报告不能接受为模型基线")
    if not gate(report)["passed"] or any(row["run"]["status"] != "completed" for row in report["cases"]):
        raise ValueError("未运行、未完成或硬门槛未通过的报告不能接受为基线")
    required = "expectation_pass_rate" if report["scope"].startswith("agent-") else "verdict_accuracy"
    observation = report["summary"].get(required, {})
    if not report["cases"] or observation.get("observed", 0) != len(report["cases"]):
        raise ValueError("基线必须逐笔观测核心指标，不能以部分缺测均值代表完整运行")
    target = require_development_path(target)
    current = json.loads(target.read_text()) if target.exists() else {}
    if current.get("schema") != "evaluation-baselines-v2":
        current = {"schema": "evaluation-baselines-v2", "legacy": current, "entries": {}}
    current["entries"][baseline_key(report)] = {
        "split": report.get("split"),
        "summary": report["summary"],
        "provenance": report["provenance"],
        "reviewer": reviewer.strip(),
        "accepted_at": datetime.now(UTC).isoformat(),
        "report_sha256": expected_sha256,
        "source_report": str(report_path.resolve()),
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".pending")
    temporary.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(target)


def main() -> int:
    parser = argparse.ArgumentParser(description="显式接受已审阅评测报告作为对应范围基线")
    parser.add_argument("--accept", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, default=Path("evals/baseline.json"))
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    accept_baseline(args.accept, args.baseline, reviewer=args.reviewer, expected_sha256=args.sha256)
    logger.info("已接受明确确认的报告；各评测层基线独立保存。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
