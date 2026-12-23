"""EVL-T11: explicit ideal-input evaluation, isolated from business repositories."""

from __future__ import annotations

import argparse
import copy
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from loguru import logger

from loanreview.review.engine import evaluate_facts
from loanreview.rules.registry import all_specs
from loanreview.schemas import CaseFacts
from loanreview.schemas.report import derive_verdict

from .artifacts import load_artifacts, load_json, require_development_path
from .graders import evidence, outcome
from .graders.common import metric, unobserved
from .report import gate, provenance, summarize, write_report
from .run import select_cases
from .scoring import score_case


def truth_with_evidence(artifacts: dict[str, Any]) -> CaseFacts:
    facts = copy.deepcopy(artifacts["facts"])
    entries: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for file_fields in artifacts["render_log"].values():
        for key, locations in file_fields.items():
            for location in locations:
                entries.setdefault((location["doc_id"], key), []).append(location)

    def visit(value: Any, doc_id: str = "", key: str = "") -> None:
        if isinstance(value, dict):
            if "doc_id" in value and "value" not in value:
                doc_id, key = value["doc_id"], ""
            if "value" in value and "confidence" in value:
                positions = entries.get((doc_id, key), [])
                if positions:
                    first = positions[0]
                    value["evidence"] = {
                        "doc_id": doc_id,
                        "page": first["page"],
                        "text": first["line_text"][:2000],
                        "field_key": key,
                        "bbox": first.get("bbox"),
                        "ref": None,
                    }
                return
            for child_key, child in value.items():
                if child_key not in {"documents", "evidence"}:
                    visit(child, doc_id, f"{key}.{child_key}".strip("."))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, doc_id, f"{key}.{index}".strip("."))

    visit(facts)
    return CaseFacts.model_validate(facts)


def run_rules_only(
    *,
    data_root: Path = Path("data/v2"),
    split: str = "dev",
    cases: list[str] | None = None,
    out_dir: Path = Path("evals/reports/v2"),
    truth_mode: bool = False,
    baseline: Path | None = None,
) -> tuple[Path, dict[str, Any]]:
    if not truth_mode:
        raise ValueError("L1必须显式--truth-mode；理想输入不等于材料抽取")
    selected = select_cases(data_root, split, cases)
    target = require_development_path(out_dir) / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ-rules")
    target.mkdir(parents=True, exist_ok=False)
    database = target / "evaluation_truth.sqlite"
    rows: list[dict[str, Any]] = []
    seeds: list[dict[str, Any]] = []
    # This schema cannot be opened as a business case store or used by MCP.
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE evaluation_truth(case_id TEXT PRIMARY KEY, final_state_json TEXT NOT NULL)")
        for path in selected:
            started = perf_counter()
            artifacts = load_artifacts(path)
            facts = truth_with_evidence(artifacts)
            findings = evaluate_facts(facts, client=None)
            verdict = derive_verdict(findings, all_specs())
            state = {
                "schema": "loanreview-final-state-v2",
                "case_id": facts.case_id,
                "synthetic_truth_input": True,
                "documents": [doc.model_dump(mode="json") for doc in facts.documents],
                "findings": [finding.model_dump(mode="json") for finding in findings],
                "finding_history": [finding.model_dump(mode="json") for finding in findings],
                "report": {"verdict": verdict.value},
                "fields": None,
                "conditions": None,
                "audits": None,
                "decisions": None,
                "facts": facts.model_dump(mode="json"),
            }
            run: dict[str, Any] = {
                "status": "completed",
                "model_executed": False,
                "mode": "explicit_truth_local_rules",
                "tokens_in": 0,
                "tokens_out": 0,
                "latency_s": perf_counter() - started,
            }
            metrics = score_case(None, artifacts, [], run)
            metrics.update(
                outcome.grade(
                    state, artifacts["truth"], {cid: spec.severity.value for cid, spec in all_specs().items()}
                )
            )
            metrics.update(evidence.grade(state, artifacts["truth"]))
            metrics.update(
                unobserved(
                    [
                        "classification_accuracy",
                        "digital_field_accuracy",
                        "scanned_field_accuracy",
                        "reference_hit_rate",
                        "condition_recall",
                        "condition_mapping_accuracy",
                    ],
                    "L1理想输入，不测抽取/条件解析",
                )
            )
            metrics.update({"tokens_in": metric(0), "tokens_out": metric(0), "latency_s": metric(run["latency_s"])})
            row = {"case_id": facts.case_id, "repeat": 1, "run": run, "metrics": metrics}
            folder = target / facts.case_id
            folder.mkdir()
            (folder / "final_state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
            (folder / "metrics.json").write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
            db.execute(
                "INSERT INTO evaluation_truth VALUES (?,?)", (facts.case_id, json.dumps(state, ensure_ascii=False))
            )
            rows.append(row)
            seeds.append({"case_id": facts.case_id, "seed": artifacts["manifest"].get("seed")})
        db.commit()
    report: dict[str, Any] = {
        "schema": "loanreview-evaluation-v2",
        "scope": "rules-truth-v2",
        "split": split,
        "execution": "local_rules_with_explicit_ideal_facts",
        "provenance": provenance(seeds=seeds, policy_versions=[]),
        "cases": rows,
        "summary": summarize(rows),
        "limitations": [
            "本报告显式使用独立生成的facts_truth理想值，仅写evaluation_truth隔离库，不能视为抽取或智能体效果。",
            "证据仅挂回render_log已有原文/位置；生成器visual_truth是理想视觉标注，未实测OCR或视觉模型。",
            "未调用外部语义judge；近义语义仍采用保守人工处理，不承诺L1结论准确率100%。",
        ],
    }
    report["acceptance"] = {
        "requirement": "EVL-T11",
        "target_verdict_accuracy": 1.0,
        "observed_verdict_accuracy": report["summary"]["verdict_accuracy"]["mean"],
        "met": report["summary"]["verdict_accuracy"]["mean"] == 1.0,
        "reason": "无外部语义judge的本地保守结果；不为达到目标改动预先声明的答案",
    }
    report["gate"] = gate(report, load_json(baseline) if baseline and baseline.exists() else None)
    return write_report(report, target / "report.json"), report


def main() -> int:
    parser = argparse.ArgumentParser(description="L1理想事实规则评测，与实际录入和模型能力隔离")
    parser.add_argument("--truth-mode", action="store_true")
    parser.add_argument("--data-root", type=Path, default=Path("data/v2"))
    parser.add_argument("--split", choices=["dev", "evolution"], default="dev")
    parser.add_argument("--cases")
    parser.add_argument("--out-dir", type=Path, default=Path("evals/reports/v2"))
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    path, report = run_rules_only(
        data_root=args.data_root,
        split=args.split,
        truth_mode=args.truth_mode,
        cases=args.cases.split(",") if args.cases else None,
        out_dir=args.out_dir,
        baseline=args.baseline,
    )
    logger.info(
        "L1报告：{}；accuracy={}；BLOCKER={}",
        path,
        report["summary"]["verdict_accuracy"]["mean"],
        report["summary"]["blocker_false_releases"]["sum"],
    )
    return int(report["gate"]["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
