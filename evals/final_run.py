"""One-shot final coordinator; development tests inject only temporary synthetic fixtures.

Answers remain in the evaluation host. Agents see only a hash-verified neutral
material view. No CLI switch changes the freeze date, retries a consumed attempt,
or grants ordinary development loaders access to the sealed corpus.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from loanreview.config import Settings as ServiceSettings
from loanreview.harness.mcp_proc import McpProcess
from loanreview.harness.run_case import run_case
from loanreview.harness.run_evidence import recovery
from loanreview.harness.settings import Settings as RuntimeSettings
from loanreview.harness.simulated_officer import SimulatedOfficer
from loanreview.harness.tool_models import effective_service_settings
from loanreview.store.agent_store import open_agent_case
from loanreview.store.repository import Repository

from .artifacts import ROOT, require_development_path
from .export_state import export_state
from .final import FinalGuardError, reserve_attempt, validate_preconditions
from .final_source import validate_source_location, verify_frozen_source
from .report import gate, provenance, summarize, write_report
from .run import read_events
from .scoring import score_case

EXPECTED_FINAL_CASES = 10


def _service_configuration(service: ServiceSettings, home: Path, materials: Path) -> ServiceSettings:
    updates: dict[str, Any] = {
        "lr_home": home, "var_dir": home, "db_url": f"sqlite:///{home / 'review.db'}",
        "data_dir": materials, "lr_allowed_roots": str(materials), "ocr_backend": "vlm",
    }
    return effective_service_settings(service).model_copy(update=updates, deep=True)


def _failure_row(case_id: str, reason: str, known: dict[str, Any] | None = None) -> dict[str, Any]:
    # No fabricated zero usage or business accuracy when execution was not observed.
    run = {"model_executed": False, **(known or {}), "status": "failed", "message": reason}
    return {"case_id": case_id, "repeat": 1, "run": run,
            "metrics": score_case(None, {"truth": {}}, read_events(run.get("trajectory")), run)}


async def evaluate_final(
    *, directory: Path, out_dir: Path, confirmed: bool, reviewer: str,
    revision: str, source_package: Path, runtime: RuntimeSettings, service: ServiceSettings,
    source_root: Path = ROOT,
) -> tuple[Path, dict[str, Any]]:
    validate_preconditions(confirmed=confirmed, reviewer=reviewer, revision=revision,
                           runtime=runtime, service=service)
    validate_source_location(source_package, source_root, directory)
    frozen = verify_frozen_source(revision, source_package, root=source_root)
    output = require_development_path(out_dir)
    sealed = directory.expanduser().absolute()
    if output.exists() or output.is_relative_to(sealed) or sealed.is_relative_to(output):
        raise FinalGuardError("invalid_output", "最终输出须为独立且不存在的目录")
    reservation = reserve_attempt(directory, confirmed=confirmed, reviewer=reviewer, revision=revision,
                                  runtime=runtime, service=service)
    # After this line every failure consumes the attempt. Never remove .opened.
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    rows: list[dict[str, Any]] = []
    manifest = None
    failure_code = None
    seeds, policies = [], []
    current_id = None
    known: dict[str, Any] | None = None
    try:
        from .context import apply_context, parse_context
        from .final_artifacts import load_final_case, load_final_manifest, prepare_review_inputs

        manifest = load_final_manifest(reservation)
        if len(manifest.case_ids) != EXPECTED_FINAL_CASES:
            raise FinalGuardError("invalid_case_count", "正式封存评测必须包含规格声明的十笔案件")
        for case_id in manifest.case_ids:
            current_id, known = case_id, None
            folder = output / case_id
            folder.mkdir(mode=0o700)
            home = folder / "lr"
            state, events = None, []
            # Detect source edits between cases without consuming or exposing another case.
            verify_frozen_source("source-sha256:" + str(frozen["package_sha256"]), source_package, root=source_root)
            artifacts = load_final_case(reservation, case_id, manifest=manifest)
            view = prepare_review_inputs(reservation, case_id, folder, manifest=manifest)
            context = parse_context(artifacts.get("evaluation_context") or {"synthetic": True})
            repo = Repository(_service_configuration(service, home, view.case_dir.parent))
            repo.settings.swarm_token_budget = runtime.token_budget
            seeds.append({"case_id": case_id, "seed": artifacts["manifest"].get("seed")})
            try:
                registered_case = open_agent_case(repo, view.case_dir)
                apply_context(repo, context, case_id=registered_case)
                async with McpProcess(home, allowed_roots=[view.case_dir.parent], port=0,
                                      llm_enabled=True, service_settings=repo.settings) as process:
                    execution = runtime.model_copy(update={
                        "mcp_host": "127.0.0.1", "mcp_port": process.port,
                        "openjiuwen_home": folder / "sdk",
                    })

                    def current() -> dict[str, Any]:
                        brief = process.case_state()
                        return export_state(process.database, brief["case_id"]) if brief else {}

                    officer = SimulatedOfficer(artifacts["truth"], current)
                    result = await run_case(view.case_dir, repo=repo, out_dir=folder,
                                            settings=execution, officer=officer)
                    known = asdict(result)
                    events = read_events(result.trajectory)
                    events.append({"kind": "officer_summary", "data": {"unmatched": len(officer.unmatched)}})
                    if result.case_id:
                        state = export_state(process.database, result.case_id, folder / "final_state.json")
                        policies.extend(state["policy_versions"])
            except Exception:
                known = recovery(folder, home / "review.db", known=known, isolated=True)
                # Recovery returns persisted evidence, never an invented clean run.
                known["status"] = "failed"
                known["message"] = "最终SDK/MCP执行或收尾失败；保留已落盘用量与轨迹，不允许重试"
                events = read_events(known.get("trajectory"))
                if known.get("case_id") and (home / "review.db").is_file():
                    try:
                        state = export_state(home / "review.db", known["case_id"], folder / "final_state.json")
                    except Exception:
                        state = None
            finally:
                repo.engine.dispose()
            assert known is not None
            verify_frozen_source("source-sha256:" + str(frozen["package_sha256"]), source_package, root=source_root)
            row = {
                "case_id": case_id, "repeat": 1, "run": known,
                "input_provenance": view.provenance,
                "evaluation_context_sha256": artifacts["source_hashes"].get("evaluation_context.json"),
                "metrics": score_case(state, artifacts, events, known),
            }
            (folder / "metrics.json").write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
            rows.append(row)
    except asyncio.CancelledError:
        failure_code = "final_cancelled"
        if current_id:
            known = recovery(output / current_id, output / current_id / "lr/review.db", known=known, isolated=True)
        raise
    except Exception as exc:
        # Full exception text may contain credentials or untrusted source text.
        failure_code = exc.code if isinstance(exc, FinalGuardError) else "final_execution_failed"
        if current_id:
            known = recovery(output / current_id, output / current_id / "lr/review.db", known=known, isolated=True)
    finally:
        completed = {row["case_id"] for row in rows}
        if manifest is not None:
            for case_id in manifest.case_ids:
                if case_id not in completed:
                    rows.append(_failure_row(case_id, "最终评测序列中断；本次一次性标记已消费",
                                             known if current_id == case_id else None))
        report: dict[str, Any] = {
            "schema": "loanreview-evaluation-v2", "scope": "final-v2", "split": "test",
            "execution": "actual_sdk" if any(row["run"].get("model_executed") for row in rows) else "not_run",
            "provenance": {**provenance(runtime, seeds=seeds, policy_versions=policies),
                           "frozen_source": frozen,
                           "final_manifest_sha256": manifest.sha256 if manifest else None,
                           "model_aliases": {name: {"provider": alias.provider, "model": alias.model}
                                             for name, alias in {"main": runtime.main, "reader": runtime.reader,
                                                 "judge": service.lr_model_judge, "vlm": service.lr_model_vlm}.items()},
                           "semantic_pass_threshold": service.semantic_pass_threshold,
                           "token_budget": runtime.token_budget, "case_timeout_s": runtime.case_timeout_s,
                           "opened_at": reservation.opened_at, "reviewer": reviewer},
            "attempt": {"consumed": True, "automatic_retry_allowed": False, "failure_code": failure_code},
            "cases": rows, "summary": summarize(rows),
            "limitations": [
                "标注仅由评测宿主和synthetic审核员读取；模型输入目录只有材料和中性日期清单。",
                "即使失败也不自动清理标记或重试；普通开发入口仍拒绝封存集。",
                "没有人工校准标签的说明质量仍为未观测，不能由脚本生成评分冒充人工。",
            ],
        }
        report["gate"] = gate(report)
        if any(row["run"].get("status") != "completed" for row in rows):
            report["gate"]["passed"] = False
            report["gate"]["exit_code"] = report["gate"]["exit_code"] or 2
            report["gate"]["unobserved"].append("正式评测要求逐案完成定稿，待人工不算完成")
        if failure_code:
            report["gate"]["passed"], report["gate"]["exit_code"] = False, 1
            report["gate"]["failures"].append(failure_code)
        path = write_report(report, output / "report.json")
    return path, report


def execute_cli(args: Any) -> int:
    from pydantic import ValidationError

    try:
        runtime = RuntimeSettings()
        service = ServiceSettings()
        path, report = asyncio.run(evaluate_final(
            directory=args.sealed_root, out_dir=args.out_dir, confirmed=args.i_know_this_is_final,
            reviewer=args.reviewer or "", revision=args.revision or "", source_package=args.source_package,
            runtime=runtime, service=service,
        ))
    except FinalGuardError as exc:
        print(json.dumps({"status": "refused", "code": exc.code, "marker_created": False,
                          "sealed_data_accessed": False}, ensure_ascii=False))
        return 2
    except ValidationError:
        print(json.dumps({"status": "not_configured", "marker_created": False, "sealed_data_accessed": False}))
        return 2
    except Exception:
        # Failure after reservation can leave only .opened if disk writing failed.
        print(json.dumps({"status": "failed", "reason": "检查输出目录与一次性标记；不得自动重试"}, ensure_ascii=False))
        return 1
    print(json.dumps({"status": report["execution"], "report": str(path),
                      "attempt_consumed": True, "quality_passed": report["gate"]["passed"]}, ensure_ascii=False))
    return int(report["gate"]["exit_code"])
