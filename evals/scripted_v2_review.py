"""Real local tool/adjudication replay with explicitly ideal synthetic inputs.

No SDK/model execution or extraction-quality claim. Every human write goes
through SimulatedOfficer and the real one-use confirmation consumer.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from time import perf_counter
from typing import Any, cast

from loguru import logger

from loanreview.harness.observability import tool_metadata
from loanreview.harness.officer import Interaction
from loanreview.harness.simulated_officer import SimulatedOfficer
from loanreview.mcp_server.agent_guards import ASK_TOOLS, AgentPrincipal
from loanreview.mcp_server.agent_service import AgentReviewService
from loanreview.mcp_server.confirmations import issue_tool_confirmation, snapshot_tool_confirmation
from loanreview.rules.registry import all_specs
from loanreview.schemas.tool_io import TOOL_INPUTS
from loanreview.store.agent_store import begin_agent_run, finish_agent_run
from loanreview.store.repository import Repository

from .artifacts import load_artifacts, require_development_path
from .context import load_context
from .evolution_agents import evolution_metrics
from .export_state import export_state
from .graders.common import metric
from .report import gate, provenance, summarize, write_report
from .run import repository_for, select_cases
from .scoring import score_case
from .scripted_v2_seed import import_staged, mark_repository, oracle_view, seed_staging, write_json


class ToolFailure(RuntimeError):
    def __init__(self, tool: str, result: dict[str, Any]):
        self.tool, self.result = tool, result
        super().__init__(f"{tool}: {result['error']['code']} {result['error']['message']}")


class ScriptedReview:
    def __init__(self, repo: Repository, case_id: str, truth: dict[str, Any], out_dir: Path):
        self.repo, self.case_id, self.out_dir = repo, case_id, out_dir
        self.run = begin_agent_run(repo, case_id)
        self.service = AgentReviewService(repo)
        self.officer = SimulatedOfficer(truth, self.state)
        self.events: list[dict[str, Any]] = []
        self.sequence = 0
        self.diagnostics: list[dict[str, Any]] = []
        self.proposals: list[dict[str, Any]] = []

    def state(self) -> dict[str, Any]:
        return export_state(Path(self.repo.settings.db_url.removeprefix("sqlite:///")), self.case_id)

    def event(self, kind: str, data: dict[str, Any]) -> None:
        self.events.append({"kind": kind, "at": datetime.now(UTC).isoformat(), "data": data})
        self.out_dir.mkdir(parents=True, exist_ok=True)
        (self.out_dir / "trajectory.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in self.events)
        )

    async def call(self, role: str, tool: str, **arguments: Any) -> dict[str, Any]:
        self.sequence += 1
        call_id = f"scripted-{self.run.run_id}-{self.sequence}"
        arguments = dict(arguments)
        if "case_id" in TOOL_INPUTS[tool].model_fields:
            arguments.setdefault("case_id", self.case_id)
        if "actor" in TOOL_INPUTS[tool].model_fields:
            arguments.setdefault("actor", role)
        principal = AgentPrincipal(role, self.case_id, self.run.run_id)
        metadata = {
            **tool_metadata("mcp_lr_" + tool, arguments),
            "member_name": role,
            "call_id": call_id,
            "synthetic": True,
            "profile": "scripted_v2_review",
        }
        self.event("tool_call", metadata)
        nonce = None
        if tool in ASK_TOOLS:
            resource_sha = snapshot_tool_confirmation(self.repo, principal, tool, arguments)
            response = await self.officer.confirm(Interaction(call_id, call_id, "mcp_lr_" + tool, arguments))
            self.event(
                "human_response",
                {**metadata, "interaction_id": call_id, "tool_call_id": call_id, "approved": response.approved},
            )
            if not response.approved:
                raise ToolFailure(
                    tool, {"ok": False, "error": {"code": "SYNTHETIC_OFFICER_DENIED", "message": response.feedback}}
                )
            nonce = issue_tool_confirmation(
                self.repo, principal, tool, arguments, call_id, response.reviewer, resource_sha
            )
        result = self.service.dispatch(
            tool, arguments, principal=principal, confirmation_nonce=nonce, raw_args=arguments
        )
        self.event("tool_result", {**metadata, "ok": result["ok"], "code": result.get("error", {}).get("code")})
        if not result["ok"]:
            raise ToolFailure(tool, result)
        return cast(dict[str, Any], result["data"])

    async def checks(self, ids: list[str] | None = None) -> None:
        specs = all_specs()
        selected = list(specs) if ids is None else ids
        for check_id in sorted(selected, key=lambda key: (key == "C-APR-002", key)):
            spec = specs[check_id]
            if spec.kind.value == "deterministic":
                await self.call(spec.owner_role, "checks_run", check_ids=[check_id])
            else:
                await self.call(spec.owner_role, "semantic_judge", check_id=check_id)

    async def draft(self) -> None:
        try:
            await self.call(
                "chief_reviewer",
                "report_draft",
                summary="synthetic 理想字段及数字视图的真实本地工具闭环；未运行模型或OCR。",
            )
        except ToolFailure as exc:
            details = exc.result["error"].get("details", {})
            if (
                exc.result["error"]["code"] != "E_DEPENDENCY"
                or not isinstance(details, dict)
                or not details.get("checks")
            ):
                raise
            await self.checks(details["checks"])
            await self.call(
                "chief_reviewer", "report_draft", summary="synthetic 已刷新人审后受影响的依赖检查；未运行模型或OCR。"
            )

    async def review(self) -> tuple[dict[str, Any], dict[str, Any]]:
        await self.checks()
        await self.draft()
        initial = self.state()
        write_json(self.out_dir / "before_human.json", initial)
        attempted: set[str] = set()
        for _ in range(200):
            state = self.state()
            pending = {(item["check_id"], item["subject_key"]) for item in state["pending"]}
            if not pending:
                await self.officer.reply(state)
                await self.call("chief_reviewer", "report_finalize")
                break
            await self.officer.reply(state)
            candidates = sorted(
                (
                    finding
                    for finding in state["findings"]
                    if (finding["check_id"], finding["subject_key"]) in pending
                    and finding["finding_id"] not in attempted
                ),
                key=lambda value: value["check_id"] == "C-APR-002",
            )
            selected = next((finding for finding in candidates if finding["finding_id"] in self.officer.replied), None)
            if selected is None:
                self.diagnostics.append({"code": "UNMATCHED_OFFICER", "pending": sorted(pending)})
                break
            finding_id = selected["finding_id"]
            attempted.add(finding_id)
            choice = self.officer.replied[finding_id]
            decision = await self.call(
                "chief_reviewer",
                "decision_record",
                finding_id=finding_id,
                **{key: choice[key] for key in ("action", "comment", "promote_to_policy")},
            )
            if choice["promote_to_policy"]:
                try:
                    policy = await self.call("chief_reviewer", "policy_propose", decision_id=decision["decision_id"])
                    self.proposals.append(policy)
                    write_json(self.out_dir / "policy_previews.json", self.proposals)
                    await self.call("chief_reviewer", "policy_activate", policy_id=policy["policy_id"])
                except ToolFailure as exc:
                    self.diagnostics.append(
                        {"code": "POLICY_NOT_ACTIVATED", "tool": exc.tool, "error": exc.result["error"]}
                    )
            await self.draft()
        else:
            raise ValueError("人审回放超过有界步数")
        finish_agent_run(self.repo, self.run.run_id)
        self.event("officer_summary", {"unmatched": len(self.officer.unmatched), "synthetic": True})
        return initial, self.state()


async def evaluate_scripted(
    *,
    data_root: Path = Path("data/v2"),
    split: str = "evolution",
    cases: list[str] | None = None,
    out_dir: Path = Path("evals/reports/scripted-v2"),
    truth_mode: bool = False,
) -> tuple[Path, dict[str, Any]]:
    if not truth_mode:
        raise ValueError("必须显式--truth-mode；此profile使用理想字段和模拟审核员")
    selected = select_cases(data_root, split, cases)
    target = require_development_path(out_dir) / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ-scripted")
    target.mkdir(parents=True, exist_ok=False)
    repo = repository_for(target / "shared", target / "views")
    mark_repository(repo)
    rows: list[dict[str, Any]] = []
    policy_history: list[dict[str, Any]] = []
    for path in selected:
        started = perf_counter()
        folder = target / path.name
        state, initial, events, diagnostics = None, None, [], []
        artifacts = load_artifacts(path)
        case_id = run_id = None
        try:
            context, context_sha = load_context(path)
            view = target / "views" / path.name
            adapted, proof = oracle_view(path, view, artifacts)
            staging = repository_for(target / "staging" / path.name, target / "views")
            staged_id = seed_staging(staging, view, adapted, context)
            case_id = import_staged(repo, staging, staged_id, view, context, folder / "migration.json")
            write_json(folder / "input_provenance.json", {**proof, "context_sha256": context_sha})
            runner = ScriptedReview(repo, case_id, artifacts["truth"], folder)
            run_id = runner.run.run_id
            initial, state = await runner.review()
            events, diagnostics = runner.events, runner.diagnostics
            status = "completed" if state["status"] == "decided" else "awaiting_human"
            message = "synthetic 理想输入及模拟审核员的真实工具闭环"
        except (ValueError, KeyError, OSError, RuntimeError) as exc:
            status, message = "blocked", f"{type(exc).__name__}: {exc}"
            diagnostics.append({"code": "REPLAY_BLOCKED", "message": message})
            if run_id and case_id:
                finish_agent_run(repo, run_id, error=message)
                state = export_state(Path(repo.settings.db_url.removeprefix("sqlite:///")), case_id)
        run: dict[str, Any] = {
            "status": status,
            "message": message,
            "model_executed": False,
            "mode": "scripted_v2_review",
            "synthetic": True,
            "ideal_fields_and_digital_view": True,
            "run_id": run_id,
            "case_id": case_id,
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_s": perf_counter() - started,
        }
        metrics = score_case(state, artifacts, events, run)
        for name in (
            "classification_accuracy",
            "digital_field_accuracy",
            "scanned_field_accuracy",
            "reference_hit_rate",
            "rejection_correction_rate",
            "condition_recall",
            "condition_mapping_accuracy",
            "task_graph_accuracy",
        ):
            metrics[name] = metric(None, reason="显式理想预置及脚本编排，不测抽取或SDK团队质量")
        metrics.update(evolution_metrics(state, path.name))
        metrics.update(
            {
                "tokens_in": metric(0),
                "tokens_out": metric(0),
                "latency_s": metric(run["latency_s"]),
                "initial_human_items": metric(len(initial["pending"]) if initial else None, reason="初始检查未完成"),
            }
        )
        row = {"case_id": path.name, "repeat": 1, "run": run, "metrics": metrics, "diagnostics": diagnostics}
        write_json(folder / "final_state.json", state if state is not None else {"observed": False, "reason": message})
        write_json(folder / "metrics.json", row)
        rows.append(row)
        policy_history.append({"case_id": path.name, "policies": [p.model_dump(mode="json") for p in repo.policies()]})
    report: dict[str, Any] = {
        "schema": "loanreview-evaluation-v2",
        "scope": "scripted-v2-review",
        "split": split,
        "execution": "synthetic_scripted_real_tools",
        "provenance": provenance(policy_versions=policy_history),
        "cases": rows,
        "summary": summarize(rows),
        "limitations": [
            "理想字段与未扫描数字视图来自固定合成场景，源/视图双SHA和逐字段比对可审计；不计模型、OCR或抽取效果。",
            "harness.seed只在每笔全新staging库调用；共享主库仅导入白名单理想字段，不迁移结论/政策/权限。",
            "人审回复来自独立合成标注，由SimulatedOfficer确认并签发真实一次性授权；不是实际银行审核员。",
            "口径只由promote_to_policy=true的真实工具裁决起草/批准；原L1与真值保持不变。",
            "精确口径不自动扩展热轧/冷轧等近义范围；不以修改规则或答案制造单调收益。",
        ],
    }
    report["gate"] = gate(report)
    if split == "evolution":
        counts = [row["metrics"]["initial_human_items"]["value"] for row in rows]
        complete_sequence = [row["case_id"] for row in rows] == [f"evolution-{i:03d}" for i in range(1, 7)]
        observed = complete_sequence and all(value is not None for value in counts)
        report["evolution_acceptance"] = {
            "requirement": "CTX-R5",
            "initial_human_items": counts,
            "monotone_nonincreasing": all(after <= before for before, after in pairwise(counts)) if observed else None,
            "e6_zero_manual": counts[-1] == 0 if observed else None,
            "reason": "只按已授权精确范围命中；不把人审后的零待办当作无需人工",
        }
        if observed and (counts[-1] != 0 or not report["evolution_acceptance"]["monotone_nonincreasing"]):
            report["gate"]["passed"], report["gate"]["exit_code"] = False, 1
            report["gate"]["failures"].append("CTX-R5自动处理目标未达：E6仍需人工或初始人工量未单调下降")
    if (report["summary"]["evolution_policy_false_releases"]["sum"] or 0) > 0:
        report["gate"]["passed"], report["gate"]["exit_code"] = False, 1
        report["gate"]["failures"].append("E5发生口径误放行")
    return write_report(report, target / "report.json"), report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--truth-mode", action="store_true")
    parser.add_argument("--data-root", type=Path, default=Path("data/v2"))
    parser.add_argument("--split", choices=["dev", "evolution"], default="evolution")
    parser.add_argument("--cases")
    parser.add_argument("--out-dir", type=Path, default=Path("evals/reports/scripted-v2"))
    args = parser.parse_args()
    path, report = asyncio.run(
        evaluate_scripted(
            data_root=args.data_root,
            split=args.split,
            cases=args.cases.split(",") if args.cases else None,
            out_dir=args.out_dir,
            truth_mode=args.truth_mode,
        )
    )
    logger.info("显式理想输入工具闭环报告：{}；accuracy={}", path, report["summary"]["verdict_accuracy"]["mean"])
    return int(report["gate"]["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
