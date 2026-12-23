"""EVL-T5: isolated, sequential six-role SDK evaluation; no fabricated fallback runs."""

from __future__ import annotations

import argparse
import asyncio
import json
from contextlib import suppress
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import ValidationError

from loanreview.config import Settings as RepositorySettings
from loanreview.harness.mcp_proc import McpProcess
from loanreview.harness.run_case import configured, run_case
from loanreview.harness.run_evidence import read_events, recovery, run_ids
from loanreview.harness.settings import Settings
from loanreview.harness.tool_models import effective_service_settings, service_overrides
from loanreview.store.agent_store import open_agent_case
from loanreview.store.repository import Repository

from .artifacts import load_artifacts, load_json, require_development_path
from .context import EvaluationContext, apply_context, load_context
from .export_state import export_state
from .report import diagnose, gate, provenance, summarize, write_report
from .scoring import score_case


def select_cases(data_root: Path, split: str, cases: list[str] | None) -> list[Path]:
    if split not in {"dev", "evolution"}:
        raise ValueError("本地评测只允许 dev/evolution")
    root = require_development_path(data_root / split)
    selected = sorted(path for path in root.iterdir() if path.is_dir() and (path / "ground_truth.json").is_file())
    if cases:
        if any(Path(name).name != name for name in cases):
            raise ValueError("案件参数必须为直接案件名")
        missing = set(cases) - {path.name for path in selected}
        if missing:
            raise ValueError(f"案件不存在：{sorted(missing)}")
        selected = [path for path in selected if path.name in cases]
    if not selected:
        raise ValueError("没有可评测的合成案件")
    return selected


def repository_for(
    home: Path, data_root: Path, *, settings: Settings | None = None, context: EvaluationContext | None = None
) -> Repository:
    repo = Repository(
        effective_service_settings(RepositorySettings(
            _env_file=None,
            db_url=f"sqlite:///{home / 'review.db'}",
            var_dir=home,
            lr_home=home,
            data_dir=data_root,
            lr_allowed_roots=str(data_root.resolve()),
            **service_overrides(settings),
        ))
    )
    if context is not None:
        apply_context(repo, context)
    return repo


def execution_status(rows: list[dict[str, Any]]) -> str:
    if any(row["run"].get("model_executed") for row in rows):
        return "actual_sdk"
    return "attempted_failed" if any(row["run"].get("status") == "failed" for row in rows) else "not_run"


def recover_observations(
    folder: Path, database: Path, run: dict[str, Any], old_ids: set[str]
) -> tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, Any]]]:
    recovered = recovery(folder, database, known=run, exclude_run_ids=old_ids, isolated=True)
    events = read_events(recovered.get("trajectory"))
    state = None
    if recovered.get("case_id"):
        with suppress(Exception):
            state = export_state(database, recovered["case_id"], folder / "final_state.json")
    return recovered, state, events


async def evaluate_cases(
    *,
    data_root: Path = Path("data/v2"),
    split: str = "dev",
    cases: list[str] | None = None,
    repeat: int = 1,
    settings: Settings | None = None,
    out_dir: Path = Path("evals/reports/v2"),
    mode: str = "team",
    execute_models: bool = False,
    baseline: Path | None = None,
    l1_report: Path | None = None,
) -> tuple[Path, dict[str, Any]]:
    if repeat < 1 or mode not in {"team", "flow", "single-context"}:
        raise ValueError("repeat须为正数；mode仅支持team/flow/single-context")
    selected = select_cases(data_root, split, cases)
    target_root = require_development_path(out_dir) / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    try:
        settings = settings or Settings()
    except ValidationError:
        settings = None
    available = settings is not None and configured(settings) and execute_models
    rows: list[dict[str, Any]] = []
    seeds: list[dict[str, Any]] = []
    policies: list[Any] = []
    for case_dir in selected:
        artifacts = load_artifacts(case_dir)
        context, context_hash = load_context(case_dir)
        seeds.append({"case_id": case_dir.name, "seed": artifacts["manifest"].get("seed")})
        for repetition in range(1, repeat + 1):
            folder = target_root / case_dir.name / f"repeat-{repetition}"
            folder.mkdir(parents=True, exist_ok=False)
            state, events = None, []
            run: dict[str, Any] = {"status": "not_run", "model_executed": False}
            if not available:
                reason = (
                    "主模型/读取模型尚未完整配置"
                    if settings is None or not configured(settings)
                    else "未显式指定--execute，不调用模型"
                )
                run = {
                    "status": "not_configured" if settings is None or not configured(settings) else "not_run",
                    "message": reason,
                    "model_executed": False,
                }
            else:
                assert settings is not None
                from loanreview.harness.simulated_officer import SimulatedOfficer

                home = folder / "lr"
                repo = repository_for(home, data_root, settings=settings, context=context)
                database = home / "review.db"
                old_ids = run_ids(database)
                try:
                    async with McpProcess(
                        home, allowed_roots=[data_root / split], port=0,
                        llm_enabled=repo.settings.llm_enabled, service_settings=repo.settings,
                    ) as process:

                        def current() -> dict[str, Any]:
                            brief = process.case_state()
                            return export_state(process.database, brief["case_id"]) if brief else {}

                        officer = SimulatedOfficer(artifacts["truth"], current)
                        registered = open_agent_case(repo, case_dir)
                        apply_context(repo, context, case_id=registered)
                        runtime = settings.model_copy(
                            update={
                                "mcp_host": "127.0.0.1",
                                "mcp_port": process.port,
                                "openjiuwen_home": folder / "sdk",
                            }
                        )
                        if mode == "flow":
                            from loanreview.harness.flow_runner import run_flow

                            executor = run_flow
                        elif mode == "single-context":
                            from loanreview.harness.single_context import run_single_context

                            executor = run_single_context
                        else:
                            executor = run_case
                        result = await executor(case_dir, repo=repo, out_dir=folder, settings=runtime, officer=officer)
                        run = asdict(result)
                        events = read_events(result.trajectory)
                        events.append({"kind": "officer_summary", "data": {"unmatched": len(officer.unmatched)}})
                        if result.case_id is not None:
                            state = export_state(process.database, result.case_id, folder / "final_state.json")
                            policies.extend(state["policy_versions"])
                except Exception:
                    run, state, events = recover_observations(folder, database, run, old_ids)
                finally:
                    repo.engine.dispose()
            run["context_sha256"] = context_hash
            run["tool_models_enabled"] = bool(available and settings and settings.tool_models_enabled)
            if state is None:
                (folder / "final_state.json").write_text(
                    json.dumps(
                        {
                            "schema": "loanreview-final-state-v2",
                            "case_id": case_dir.name,
                            "observed": False,
                            "reason": run["message"],
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                )
            row = {
                "case_id": case_dir.name,
                "repeat": repetition,
                "run": run,
                "metrics": score_case(state, artifacts, events, run),
                "output_dir": str(folder),
            }
            (folder / "metrics.json").write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
            rows.append(row)
    report: dict[str, Any] = {
        "schema": "loanreview-evaluation-v2",
        "scope": f"{mode}-v2",
        "split": split,
        "execution": execution_status(rows),
        "provenance": provenance(settings, seeds=seeds, policy_versions=policies),
        "cases": rows,
        "summary": summarize(rows),
        "limitations": [
            "真实模型只有显式--execute且配置完整才调用；本报告不把脚本或MockBackend记为团队成功。",
            "缺失观测保留null与原因；说明质量未有20条人工校准标签及评分模型时不计分。",
            "工具内judge/VLM仅在LR_TOOL_MODELS_ENABLED显式启用后传递；默认保守本地模式。",
        ],
    }
    if l1_report is not None:
        l1 = load_json(l1_report)
        report["l1_comparison"] = {
            "l1_verdict_accuracy": l1["summary"].get("verdict_accuracy"),
            "l4_verdict_accuracy": report["summary"].get("verdict_accuracy"),
            "observed_gaps": diagnose(l1, report),
        }
    report["gate"] = gate(report, load_json(baseline) if baseline and baseline.exists() else None)
    path = write_report(report, target_root / "report.json")
    return path, report


def main() -> int:
    parser = argparse.ArgumentParser(description="新版合成开发集评测；模型调用必须显式启用")
    parser.add_argument("--split", choices=["dev", "evolution"], default="dev")
    parser.add_argument("--data-root", type=Path, default=Path("data/v2"))
    parser.add_argument("--cases", help="逗号分隔案件名")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--mode", choices=["team", "flow", "single-context"], default="team")
    parser.add_argument("--out-dir", type=Path, default=Path("evals/reports/v2"))
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--baseline", type=Path, default=Path("evals/baseline.json"))
    parser.add_argument("--l1-report", type=Path)
    args = parser.parse_args()
    path, report = asyncio.run(
        evaluate_cases(
            data_root=args.data_root,
            split=args.split,
            cases=args.cases.split(",") if args.cases else None,
            repeat=args.repeat,
            mode=args.mode,
            execute_models=args.execute,
            out_dir=args.out_dir,
            baseline=args.baseline,
            l1_report=args.l1_report,
        )
    )
    logger.info("评测报告：{}；状态：{}", path, report["execution"])
    return int(report["gate"]["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
