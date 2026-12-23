"""CTX-T6: real E1–E6 runs in one isolated repository, each with its own grant/run."""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import ValidationError

from loanreview.harness.mcp_proc import McpProcess
from loanreview.harness.run_case import configured, run_case
from loanreview.harness.run_evidence import run_ids
from loanreview.harness.settings import Settings
from loanreview.store.agent_store import open_agent_case

from .artifacts import load_artifacts, require_development_path
from .context import apply_context, load_context
from .export_state import export_state
from .graders.common import metric
from .report import gate, provenance, summarize, write_report
from .run import execution_status, read_events, recover_observations, repository_for, select_cases
from .scoring import score_case


def evaluation_officer(truth: dict[str, Any], state_provider: Callable[[], dict[str, Any]], *, policy_learning: bool):
    from loanreview.harness.officer import HumanResponse
    from loanreview.harness.simulated_officer import SimulatedOfficer

    class ControlledOfficer(SimulatedOfficer):
        async def confirm(self, request):
            if not policy_learning and request.tool_name.removeprefix("mcp_lr_") == "policy_activate":
                return HumanResponse(
                    request.interaction_id, False, self.reviewer, "synthetic无口径对照：未授权激活任何口径"
                )
            return await super().confirm(request)

    inputs = copy.deepcopy(truth)
    if not policy_learning:
        for answer in inputs.get("officer_answers", []):
            answer["promote_to_policy"] = False
    return ControlledOfficer(inputs, state_provider)


def evolution_metrics(state: dict[str, Any] | None, case_id: str) -> dict[str, Any]:
    queue = (state or {}).get("human_queue")
    hits = (state or {}).get("policy_hits")
    findings = (state or {}).get("findings")
    trap_releases = None
    if findings is not None:
        trap_releases = (
            sum(
                item["check_id"] == "C-USE-002" and item["status"] == "pass" and bool(item.get("policy_refs"))
                for item in findings
            )
            if case_id == "evolution-005"
            else 0
        )
    return {
        "evolution_manual_items": metric(len(queue) if queue is not None else None, reason="缺少实际人工队列记录"),
        "evolution_policy_hits": metric(len(hits) if hits is not None else None, reason="缺少实际口径命中记录"),
        "evolution_policy_false_releases": metric(trap_releases, reason="未观测E5实际结论"),
    }


async def evaluate_evolution(
    *,
    data_root: Path = Path("data/v2"),
    out_dir: Path = Path("evals/reports/v2"),
    settings: Settings | None = None,
    execute_models: bool = False,
    policy_learning: bool = True,
) -> tuple[Path, dict[str, Any]]:
    selected = select_cases(data_root, "evolution", None)
    if [path.name for path in selected] != [f"evolution-{number:03d}" for number in range(1, 7)]:
        raise ValueError("演进评测要求固定顺序的六笔开发场景")
    artifacts = {path.name: load_artifacts(path) for path in selected}
    contexts = {path.name: load_context(path) for path in selected}
    target = require_development_path(out_dir) / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ-evolution-agents")
    target.mkdir(parents=True, exist_ok=False)
    try:
        settings = settings or Settings()
    except ValidationError:
        settings = None
    available = settings is not None and configured(settings) and execute_models
    rows: list[dict[str, Any]] = []
    policy_history: list[dict[str, Any]] = []

    def record(
        case_id: str,
        run: dict[str, Any],
        state: dict[str, Any] | None,
        events: list[dict[str, Any]],
        policies_before: list[dict[str, Any]] | None = None,
        policies_after: list[dict[str, Any]] | None = None,
        initial_counts: dict[str, Any] | None = None,
    ) -> None:
        folder = target / case_id
        folder.mkdir(exist_ok=True)
        run["context_sha256"] = contexts[case_id][1]
        run["tool_models_enabled"] = bool(available and settings and settings.tool_models_enabled)
        metrics = score_case(state, artifacts[case_id], events, run)
        metrics.update(evolution_metrics(state, case_id))
        row = {
            "case_id": case_id,
            "output_dir": str(folder),
            "repeat": 1,
            "run": run,
            "metrics": metrics,
            "policies_before": policies_before,
            "policies_after": policies_after,
            "initial_manual_counts": initial_counts or {"all": None, "semantic": None, "source": None},
            "frozen_policy_versions": state.get("policy_versions") if state else None,
        }
        (folder / "final_state.json").write_text(
            json.dumps(
                state if state is not None else {"observed": False, "reason": run["message"]},
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
        (folder / "metrics.json").write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
        rows.append(row)

    if not available:
        for path in selected:
            record(
                path.name,
                {
                    "status": "not_configured" if settings is None or not configured(settings) else "not_run",
                    "model_executed": False,
                    "message": "模型未完整配置或未显式--execute；未运行跨案口径演进",
                },
                None,
                [],
            )
    else:
        assert settings is not None
        home = target / "lr"
        repo = repository_for(home, data_root, settings=settings, context=contexts[selected[0].name][0])
        database = home / "review.db"
        path = selected[0]
        folder = target / path.name
        folder.mkdir(exist_ok=True)
        old_ids = run_ids(database)
        run = {"status": "not_run", "model_executed": False}
        before, after = None, None
        try:
            async with McpProcess(
                home,
                allowed_roots=[data_root / "evolution"],
                port=0,
                llm_enabled=repo.settings.llm_enabled,
                service_settings=repo.settings,
            ) as process:
                runtime = settings.model_copy(
                    update={"mcp_host": "127.0.0.1", "mcp_port": process.port, "openjiuwen_home": target / "sdk"}
                )
                for path in selected:
                    folder = target / path.name
                    folder.mkdir(exist_ok=True)
                    old_ids = run_ids(database)
                    run = {"status": "not_run", "model_executed": False}
                    before = [policy.model_dump(mode="json") for policy in repo.policies()]

                    initial_counts: dict[str, Any] | None = None

                    def current() -> dict[str, Any]:
                        nonlocal initial_counts
                        from evals.graders.initial_manual import capture
                        # This runtime is sequential; latest case was opened by this run.
                        brief = process.case_state()
                        observed = export_state(process.database, brief["case_id"]) if brief else {}
                        if initial_counts is None:
                            initial_counts = capture(observed)
                        return observed

                    officer = evaluation_officer(
                        artifacts[path.name]["truth"], current, policy_learning=policy_learning
                    )
                    try:
                        apply_context(repo, contexts[path.name][0])
                        registered = open_agent_case(repo, path)
                        apply_context(repo, contexts[path.name][0], case_id=registered)
                        result = await run_case(path, repo=repo, out_dir=folder, settings=runtime, officer=officer)
                        run = asdict(result)
                        events = read_events(result.trajectory)
                        state = export_state(process.database, result.case_id) if result.case_id else None
                    except Exception:
                        run, state, events = recover_observations(folder, database, run, old_ids)
                    events.append({"kind": "officer_summary", "data": {"unmatched": len(officer.unmatched)}})
                    after = [policy.model_dump(mode="json") for policy in repo.policies()]
                    record(path.name, run, state, events, before, after, initial_counts)
                    policy_history.append({"case_id": path.name, "policies": after})
                    if run["status"] not in {"completed", "awaiting_human"}:
                        # A failed earlier case is a broken evolution sequence, not a
                        # reason to reset the database and manufacture later success.
                        break
        except Exception:
            # Includes startup and cleanup failures. Preserve the attempted case;
            # later cases remain unattempted instead of inheriting its evidence.
            run, state, events = recover_observations(folder, database, run, old_ids)
            rows[:] = [row for row in rows if row["case_id"] != path.name]
            record(path.name, run, state, events, before, after)
        finally:
            repo.engine.dispose()
        completed_ids = {row["case_id"] for row in rows}
        for path in selected:
            if path.name not in completed_ids:
                record(
                    path.name,
                    {
                        "status": "not_run",
                        "model_executed": False,
                        "message": "同库演进序列中断；未重置政策或用脚本继续",
                    },
                    None,
                    [],
                )
    counts = [row["metrics"]["evolution_manual_items"]["value"] for row in rows]
    report: dict[str, Any] = {
        "schema": "loanreview-evaluation-v2",
        "scope": "evolution-agents-v2",
        "policy_learning": policy_learning,
        "split": "evolution",
        "execution": execution_status(rows),
        "provenance": provenance(
            settings,
            seeds=[{"case_id": path.name, "seed": artifacts[path.name]["manifest"].get("seed")} for path in selected],
            policy_versions=policy_history,
        ),
        "cases": rows,
        "summary": summarize(rows),
        "manual_trajectory": {
            "per_case": counts,
            "initial_all": [row["initial_manual_counts"]["all"] for row in rows],
            "initial_semantic": [row["initial_manual_counts"]["semantic"] for row in rows],
            "first_minus_last": counts[0] - counts[-1] if counts[0] is not None and counts[-1] is not None else None,
            "reason": ("per_case为累计人工队列记录；initial_*来自首份实际观察草稿，未观察保持null；"
                       "样本业务不同，差值不等于口径因果收益"),
        },
        "limitations": [
            "E1–E6共用一份全新隔离状态库/MCP；每笔由SDK新建run、独立授权并冻结当时政策。",
            "只使用真实人工确认记录激活政策，不自动造口径、不把旧legacy脚本当团队演进。",
            "缺少模型时不立案、不写政策，人工减少量与命中率均保持未观测。",
            "政策提案保守绑定双方精确事实，不承诺未经确认的同义泛化自动命中。",
        ],
    }
    report["gate"] = gate(report)
    if (report["summary"]["evolution_policy_false_releases"]["sum"] or 0) > 0:
        report["gate"]["passed"], report["gate"]["exit_code"] = False, 1
        report["gate"]["failures"].append("E5陷阱被政策误放行")
    return write_report(report, target / "report.json"), report


def main() -> int:
    parser = argparse.ArgumentParser(description="真实六角色按E1–E6同库顺序评测，不使用legacy脚本")
    parser.add_argument("--data-root", type=Path, default=Path("data/v2"))
    parser.add_argument("--out-dir", type=Path, default=Path("evals/reports/v2"))
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    path, report = asyncio.run(
        evaluate_evolution(data_root=args.data_root, out_dir=args.out_dir, execute_models=args.execute)
    )
    logger.info("跨案演进报告：{}", path)
    return int(report["gate"]["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
