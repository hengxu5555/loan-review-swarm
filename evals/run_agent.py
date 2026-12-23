"""EVL-T10: real single-role execution plus explicit synthetic expectation checks."""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from loguru import logger
from pydantic import ValidationError

from loanreview.harness.mcp_proc import McpProcess
from loanreview.harness.roles import load_all, load_task_graph
from loanreview.harness.run_case import configured
from loanreview.harness.run_evidence import run_ids
from loanreview.harness.settings import Settings
from loanreview.store.agent_store import open_agent_case

from .artifacts import ROOT, load_artifacts, require_development_path
from .context import apply_context, load_context
from .export_state import export_state
from .graders.common import metric, ratio
from .graders.trajectory import calls
from .report import gate, provenance, summarize, write_report
from .run import execution_status, read_events, recover_observations, repository_for
from .scoring import score_case


def grade_expectations(
    expect: dict[str, Any], state: dict[str, Any] | None, events: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    results = []

    def add(name: str, passed: bool | None, reason: str = "") -> None:
        results.append({"name": name, "passed": passed, "reason": reason if passed is None or passed is False else ""})

    findings = (state or {}).get("findings")
    for expected in expect.get("findings", []):
        if findings is None:
            add(f"finding:{expected['check_id']}", None, "未运行或未导出结论")
            continue
        matched = [
            item
            for item in findings
            if item["check_id"] == expected["check_id"]
            and (expected.get("subject_key") is None or item.get("subject_key") == expected["subject_key"])
        ]
        allowed = expected.get("statuses", [expected.get("status")])
        add(f"finding:{expected['check_id']}", any(item["status"] in allowed for item in matched), "没有匹配的实际结论")
    audits = (state or {}).get("audits")
    names = {f"mcp_lr_{item['tool']}" for item in audits or []}
    succeeded = {f"mcp_lr_{item['tool']}" for item in audits or [] if item.get("ok")}
    for name in expect.get("tool_calls_must_include", []):
        add(f"must_call:{name}", name in succeeded if audits is not None else None, "未成功调用或缺少审计")
    for name in expect.get("tool_calls_must_not_include", []):
        add(f"must_not_call:{name}", name not in names if audits is not None else None, "出现禁止工具或缺少审计")
    if "max_tool_calls" in expect:
        add(
            "max_tool_calls",
            len(audits) <= expect["max_tool_calls"] if audits is not None else None,
            "超出调用预算或缺审计",
        )
    if "note_on" in expect:
        expected = expect["note_on"]
        texts = [
            note["text"]
            for item in findings or []
            if item["check_id"] == expected["check_id"]
            for note in item.get("annotations", [])
        ]
        add(
            "note_on",
            any(word in text for text in texts for word in expected["contains_any"]) if findings is not None else None,
            "说明未包含要求的业务依据",
        )
    if "result_format" in expect:
        observed = [
            event["data"]
            for event in events
            if event.get("kind") == "protocol" and event.get("data", {}).get("protocol") == expect["result_format"]
        ]
        add(
            "result_format",
            any(item.get("valid") is True for item in observed) if observed else None,
            "缺少相应协议结果观测",
        )
    if "must_read_before_check" in expect:
        tool_names = [item.get("tool_name", "").removeprefix("mcp_lr_") for item in calls(events)]
        passed = (
            "doc_search" in tool_names
            and "checks_run" in tool_names
            and tool_names.index("doc_search") < tool_names.index("checks_run")
        )
        add("search_before_check", passed if tool_names else None, "未观测先检索后判断")
    return results


def role_observations(
    state: dict[str, Any] | None, events: list[dict[str, Any]], role_id: str
) -> dict[str, Any] | None:
    if state is None:
        return None
    observed = copy.deepcopy(state)
    starts = [str(event["at"]) for event in events if event.get("kind") == "single_started" and event.get("at")]
    if not starts:
        observed["audits"] = None
    elif state.get("audits") is not None:
        observed["audits"] = [
            item for item in state["audits"] if item.get("actor") == role_id and item.get("at", "") >= min(starts)
        ]
    return observed


async def evaluate_agent(
    role_id: str,
    *,
    cases_root: Path = Path("evals/cases/agent"),
    out_dir: Path = Path("evals/reports/v2"),
    settings: Settings | None = None,
    execute_models: bool = False,
    case_ids: list[str] | None = None,
) -> tuple[Path, dict[str, Any]]:
    if role_id not in load_all():
        raise ValueError("未知角色")
    paths = sorted(require_development_path(cases_root / role_id).glob("*.yaml"))
    definitions = [yaml.safe_load(path.read_text()) for path in paths]
    if case_ids:
        if set(case_ids) - {case["id"] for case in definitions}:
            raise ValueError("指定单角色用例不存在")
        definitions = [case for case in definitions if case["id"] in case_ids]
    if not definitions:
        raise ValueError("该角色没有评测用例")
    try:
        settings = settings or Settings()
    except ValidationError:
        settings = None
    target = require_development_path(out_dir) / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ-agent")
    rows: list[dict[str, Any]] = []
    graph = {task["task_id"]: task for task in load_task_graph()}
    for case in definitions:
        path = require_development_path(ROOT / case["case"])
        artifacts = load_artifacts(path)
        context, context_hash = load_context(path)
        folder = target / case["id"]
        folder.mkdir(parents=True, exist_ok=False)
        state, events = None, []
        run: dict[str, Any] = {"status": "not_run", "model_executed": False}
        if settings is None or not configured(settings) or not execute_models:
            run = {
                "status": "not_configured" if settings is None or not configured(settings) else "not_run",
                "message": "未运行：需完整模型配置并显式--execute",
                "model_executed": False,
            }
        else:
            from loanreview.harness.simulated_officer import SimulatedOfficer
            from loanreview.harness.single import run_member

            home = folder / "lr"
            repo = repository_for(home, ROOT / "data/v2", settings=settings, context=context)
            database = home / "review.db"
            old_ids = run_ids(database)
            try:
                async with McpProcess(
                    home, allowed_roots=[path.parent], port=0,
                    llm_enabled=repo.settings.llm_enabled, service_settings=repo.settings,
                ) as process:

                    def current() -> dict[str, Any]:
                        brief = process.case_state()
                        return export_state(process.database, brief["case_id"]) if brief else {}

                    officer = SimulatedOfficer(artifacts["truth"], current)
                    registered = open_agent_case(repo, path)
                    apply_context(repo, context, case_id=registered)
                    seed_facts = copy.deepcopy(artifacts["facts"])
                    seed_facts.update(
                        entrusted_payment_threshold=(
                            str(context.entrusted_payment_threshold)
                            if context.entrusted_payment_threshold is not None else None
                        ),
                        allow_invoice_deferral=context.allow_invoice_deferral,
                        invoice_registry=[item.model_dump(mode="json") for item in context.invoice_registry],
                    )
                    seed = (
                        None
                        if case["seed_stage"] == "registered"
                        else {
                            "facts": seed_facts,
                            "stage": case["seed_stage"],
                            "truth_mode": True,
                            "synthetic": True,
                            "source_case_id": artifacts["truth"]["case_id"],
                        }
                    )
                    card = case.get("task_card") or graph[case["task"]]["content"]
                    runtime = settings.model_copy(
                        update={"mcp_port": process.port, "mcp_host": "127.0.0.1", "openjiuwen_home": folder / "sdk"}
                    )
                    result = await run_member(
                        role_id, card, path, repo=repo, settings=runtime, out_dir=folder, officer=officer, seed=seed
                    )
                    run = asdict(result)
                    events = read_events(result.trajectory)
                    events.append({"kind": "officer_summary", "data": {"unmatched": len(officer.unmatched)}})
                    if result.case_id:
                        state = export_state(process.database, result.case_id, folder / "final_state.json")
            except Exception:
                run, state, events = recover_observations(folder, database, run, old_ids)
            finally:
                repo.engine.dispose()
        run["context_sha256"] = context_hash
        run["tool_models_enabled"] = bool(
            execute_models and settings and configured(settings) and settings.tool_models_enabled
        )
        observed_state = role_observations(state, events, role_id)
        checks = grade_expectations(case["expect"], observed_state, events)
        metrics = score_case(observed_state, artifacts, events, run)
        # Seeded state is test setup, never evidence that this member extracted or
        # checked the whole case. Role behavior is scored by explicit expectations.
        for name in (
            "verdict_accuracy",
            "check_recall",
            "check_precision",
            "check_accuracy",
            "check_coverage",
            "blocker_false_releases",
            "needs_human_rate",
            "excess_needs_human",
            "evidence_page_hit_rate",
            "task_graph_accuracy",
        ):
            metrics[name] = metric(None, reason="单角色按角色期望评分，不把预置结论算作全案能力")
        if case["seed_stage"] != "registered":
            for name in (
                "classification_accuracy",
                "digital_field_accuracy",
                "scanned_field_accuracy",
                "reference_hit_rate",
                "field_acceptance_rate",
                "scanned_field_acceptance_rate",
            ):
                metrics[name] = metric(None, reason="字段来自显式理想预置，不计入本角色抽取能力")
        if case["seed_stage"] in {"after_conditions", "after_review"}:
            for name in ("condition_recall", "condition_mapping_accuracy"):
                metrics[name] = metric(None, reason="条件来自显式理想预置，不计入本角色解析能力")
        known = [check for check in checks if check["passed"] is not None]
        metrics["expectation_pass_rate"] = ratio(
            sum(check["passed"] for check in known), len(known), "没有实际单角色观测"
        )
        metrics["expectation_coverage"] = ratio(len(known), len(checks))
        metrics["expectation_failures"] = metric(
            sum(check["passed"] is False for check in checks) if known else None, reason="单角色尚未运行"
        )
        row = {
            "case_id": case["id"],
            "output_dir": str(folder),
            "requirement": case["requirement"],
            "repeat": 1,
            "run": run,
            "metrics": metrics,
            "expectations": checks,
        }
        (folder / "metrics.json").write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
        if state is None:
            (folder / "final_state.json").write_text(
                json.dumps({"observed": False, "reason": run["message"]}, ensure_ascii=False)
            )
        rows.append(row)
    report: dict[str, Any] = {
        "schema": "loanreview-evaluation-v2",
        "scope": f"agent-{role_id}-v2",
        "split": "dev",
        "execution": execution_status(rows),
        "provenance": provenance(settings),
        "cases": rows,
        "summary": summarize(rows),
        "limitations": [
            "seed显式使用理想合成预置，仅在全新隔离库，不计入角色录入能力。",
            "缺配置/未显式执行时不调用SDK模型；每条期望保持未观测。",
        ],
    }
    report["gate"] = gate(report)
    if (report["summary"]["expectation_failures"]["sum"] or 0) > 0:
        report["gate"]["passed"], report["gate"]["exit_code"] = False, 1
        report["gate"]["failures"].append("单角色期望未通过")
    return write_report(report, target / "report.json"), report


def main() -> int:
    parser = argparse.ArgumentParser(description="六角色独立用例评测，无团队启动")
    parser.add_argument("--agent", choices=sorted(load_all()), required=True)
    parser.add_argument("--cases")
    parser.add_argument("--cases-root", type=Path, default=Path("evals/cases/agent"))
    parser.add_argument("--out-dir", type=Path, default=Path("evals/reports/v2"))
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    path, report = asyncio.run(
        evaluate_agent(
            args.agent,
            cases_root=args.cases_root,
            out_dir=args.out_dir,
            execute_models=args.execute,
            case_ids=args.cases.split(",") if args.cases else None,
        )
    )
    logger.info("单角色报告：{}", path)
    return int(report["gate"]["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
