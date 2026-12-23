"""WS2 public plans and explicitly authorized real-model campaigns.

Planning never instantiates Settings, reads .env or resolves secret variables.
Approval covers a content hash of public models, budgets, data and source files.
The CLI never opens the sealed split and never substitutes a scripted run.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from evals.artifacts import ROOT, load_json, require_development_path
from loanreview.harness.roles import ROLE_IDS

PROFILES = ("roles", "matrix", "dev20", "team-flow", "evolution", "scans", "ablation", "repeats")


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


class AliasConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: str = Field(min_length=1)
    api_base: str
    model: str = Field(min_length=1)
    api_key_env: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,100}$")
    temperature: float = Field(default=0.1, ge=0, le=2)

    @field_validator("api_base")
    @classmethod
    def public_endpoint(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("模型地址须为不带凭据或查询参数的HTTP(S)地址")
        if parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("非本机模型地址必须HTTPS")
        return value


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    aliases: dict[str, AliasConfig]

    @field_validator("aliases")
    @classmethod
    def four_aliases(cls, value: dict[str, AliasConfig]) -> dict[str, AliasConfig]:
        if set(value) != {"main", "reader", "judge", "vlm"}:
            raise ValueError("每个候选须声明main/reader/judge/vlm四别名；配置文件只能写密钥环境变量名")
        return value


class CampaignConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    candidates: list[Candidate] = Field(min_length=1, max_length=3)
    selected: str | None = None
    token_budget: int = Field(default=600_000, ge=1, le=2_000_000)
    case_timeout_s: int = Field(default=900, ge=1, le=900)
    tool_models_enabled: bool = True
    ocr_backend: str = "vlm"

    @model_validator(mode="after")
    def valid_selection(self) -> CampaignConfig:
        ids = [item.id for item in self.candidates]
        if len(set(ids)) != len(ids) or (self.selected is not None and self.selected not in ids):
            raise ValueError("候选ID重复或selected不存在")
        if self.ocr_backend not in {"none", "vlm", "tesseract"}:
            raise ValueError("OCR后端无效")
        return self


def build_plan(config: CampaignConfig, profiles: list[str], data_root: Path = Path("data/v2")) -> dict[str, Any]:
    if not profiles or set(profiles) - set(PROFILES) or len(profiles) != len(set(profiles)):
        raise ValueError("评测profile无效或重复")
    root = require_development_path(data_root)
    if root != (ROOT / "data/v2").resolve():
        raise ValueError("复赛统一入口仅使用仓库固定公开data/v2；不接受其他或封存路径")
    # Fixed public development corpus; never discover directories outside these IDs.
    cases = [(split, f"{split}-{i:03d}") for split, n in (("dev", 20), ("evolution", 6)) for i in range(1, n + 1)]
    sources: dict[str, str] = {}
    scanned: list[dict[str, Any]] = []
    for split, case_id in cases:
        folder = root / split / case_id
        manifest = load_json(folder / "manifest.json")
        if manifest.get("case_id") != case_id:
            raise ValueError("材料索引案件名不匹配")
        for name in (
            "manifest.json",
            "ground_truth.json",
            "facts_truth.json",
            "render_log.json",
            "evaluation_context.json",
        ):
            path = require_development_path(folder / name)
            sources[f"{split}/{case_id}/{name}"] = hashlib.sha256(path.read_bytes()).hexdigest()
        for entry in manifest["files"]:
            file = Path(entry["file"])
            if file.name != str(file):
                raise ValueError("材料索引文件名越界")
            path = require_development_path(folder / "docs" / file)
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            if actual != entry["sha256"]:
                raise ValueError("原始材料与索引摘要不一致")
            sources[f"{split}/{case_id}/docs/{file}"] = actual
            scanned.extend(
                {"split": split, "case_id": case_id, "file": str(file), "page": page}
                for page in entry.get("scanned_pages", [])
            )
    selected = config.selected or config.candidates[0].id
    jobs: list[dict[str, Any]] = []

    def add(profile: str, *, kind: str = "cases", candidate: str = selected, **kwargs: Any) -> None:
        jobs.append(
            {
                "id": f"{len(jobs) + 1:03d}-{profile}-{candidate}",
                "profile": profile,
                "kind": kind,
                "candidate": candidate,
                "expected_models": {
                    name: alias.model
                    for item in config.candidates
                    if item.id == candidate
                    for name, alias in item.aliases.items()
                },
                "token_budget": config.token_budget,
                "case_timeout_s": config.case_timeout_s,
                **kwargs,
            }
        )

    for profile in profiles:
        if profile == "roles":
            for role in ROLE_IDS:
                import yaml

                ids = [
                    yaml.safe_load(path.read_text())["id"]
                    for path in sorted((ROOT / "evals/cases/agent" / role).glob("*.yaml"))
                ]
                add(profile, kind="role", role=role, expected_case_ids=ids)
        elif profile == "matrix":
            if not 2 <= len(config.candidates) <= 3:
                raise ValueError("模型选型要求2至3个明确候选")
            for candidate in config.candidates:
                add(profile, candidate=candidate.id, cases=["dev-001", "dev-002"], repeat=2, mode="team")
        elif profile == "dev20":
            add(profile, cases=[f"dev-{i:03d}" for i in range(1, 21)], repeat=1, mode="team")
        elif profile == "team-flow":
            for mode in ("team", "flow"):
                add(profile, cases=["dev-001", "dev-002"], repeat=2, mode=mode)
        elif profile == "evolution":
            add(profile, kind="evolution", policy_learning=True)
        elif profile == "scans":
            add(profile, kind="scans", pages=scanned)
        elif profile == "repeats":
            add(profile, cases=["dev-001", "dev-002"], repeat=3, mode="team", require_finalized=True)
        elif profile == "ablation":
            for mode in ("team", "single-context"):
                add(profile, cases=["dev-001", "dev-002"], repeat=2, mode=mode, reader_to_main=True)
            for sequential in (False, True):
                add(profile, cases=["dev-001", "dev-002"], repeat=2, mode="flow", sequential=sequential)
            for learning in (False, True):
                add(profile, kind="evolution", policy_learning=learning)
    for job in jobs:
        if job.get("reader_to_main"):
            job["expected_models"]["reader"] = job["expected_models"]["main"]
        if job["kind"] == "evolution":
            job["expected_case_ids"] = [f"evolution-{i:03d}" for i in range(1, 7)]
        job["planned_case_runs"] = (
            len(job.get("cases", [])) * job.get("repeat", 1)
            or len(job.get("expected_case_ids", []))
            or len({page["case_id"] for page in job.get("pages", [])})
        )
    code_files = [
        path
        for base in ("src/loanreview", "evals", "agents", "skills", "flows")
        for path in (ROOT / base).rglob("*")
        if path.is_file()
        and path.suffix in {".py", ".yaml", ".md", ".json"}
        and not any(part in {"reports", "__pycache__"} for part in path.relative_to(ROOT).parts)
    ]
    content = {
        "schema": "loanreview-campaign-v1",
        "execution": "not_run",
        "metrics": None,
        "config": config.model_dump(mode="json"),
        "profiles": profiles,
        "data_root": str(root),
        "sources": sources,
        "source_hashes": {
            str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(code_files)
        },
        "scan_pages": len(scanned),
        "planned_case_runs": sum(job["planned_case_runs"] for job in jobs),
        "nominal_token_envelope": sum(job["planned_case_runs"] for job in jobs) * config.token_budget,
        "jobs": jobs,
        "limitations": [
            "计划不读取密钥、不发模型请求；真实指标尚未观测。",
            "序贯角色baseline沿用独立角色上下文与最小权限，不称单一上下文Agent。",
            "模拟审核员使用离线声明答案；不能代表真实审核员判断质量。",
            "预算为每案上限；并发在途响应可能越限，越限后停止后续调用。",
        ],
    }
    return {**content, "plan_sha256": digest(content)}


def runtime_settings(config: CampaignConfig, candidate_id: str) -> Any:
    from loanreview.harness.settings import ModelAlias, Settings

    candidate = next(item for item in config.candidates if item.id == candidate_id)
    missing = [name for name, alias in candidate.aliases.items() if not os.environ.get(alias.api_key_env, "").strip()]
    if missing:
        raise ValueError("未配置密钥别名：" + ",".join(missing))
    if any(".invalid" in alias.api_base or "OWNER_SET" in alias.model for alias in candidate.aliases.values()):
        raise ValueError("候选仍为占位配置，未运行")
    aliases: dict[str, Any] = {
        f"LR_MODEL_{name.upper()}": ModelAlias(
            _env_file=None, **alias.model_dump(exclude={"api_key_env"}), api_key=os.environ[alias.api_key_env]
        )
        for name, alias in candidate.aliases.items()
    }
    return Settings(
        _env_file=None,
        **aliases,
        LR_TOOL_MODELS_ENABLED=config.tool_models_enabled,
        OCR_BACKEND=config.ocr_backend,
        SWARM_TOKEN_BUDGET=config.token_budget,
        SWARM_CASE_TIMEOUT_S=config.case_timeout_s,
        LR_SKILL_EVOLUTION_ENABLED=False,
        LR_COMPRESSION_AFTER_ITERATION=0,
        LR_FLOW_SEQUENTIAL_ROLES=False,
    )


def validate_report(job: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    rows = report.get("cases", [])
    missing, failures = [], []
    expected = (
        {(name, repeat) for name in job.get("cases", []) for repeat in range(1, job.get("repeat", 1) + 1)}
        if job["kind"] == "cases"
        else None
    )
    if job.get("expected_case_ids"):
        expected = {(name, 1) for name in job["expected_case_ids"]}
    actual = {(row["case_id"], row.get("repeat", 1)) for row in rows}
    if expected is not None and (actual != expected or len(actual) != len(rows)):
        missing.append("案件/重复编号与授权计划不一致")
    if report.get("execution") != "actual_sdk" or not rows:
        missing.append("没有完整真实模型运行证据")
    if job.get("expected_models") and report.get("provenance", {}).get("models") != job["expected_models"]:
        missing.append("模型来源与授权候选不一致或缺失")
    if job.get("mode") and report.get("scope") != f"{job['mode']}-v2":
        failures.append("报告编排类型与授权任务不一致")
    finalized = 0
    for row in rows:
        run = row.get("run", {})
        if not run.get("model_executed") or run.get("status") not in {"completed", "awaiting_human"}:
            missing.append(f"{row['case_id']}未完成真实运行")
        usage = [run.get("tokens_in"), run.get("tokens_out")]
        valid_usage = all(type(item) is int and item >= 0 for item in usage)
        if not valid_usage or sum(usage) <= 0:
            missing.append(f"{row['case_id']}无可信用量")
        elif job.get("token_budget") and sum(usage) > job["token_budget"]:
            failures.append(f"{row['case_id']}超出计划token上限")
        latency = run.get("latency_s")
        if type(latency) not in {float, int} or not 0 < latency < float("inf"):
            missing.append(f"{row['case_id']}缺可信耗时")
        elif job.get("case_timeout_s") and latency > job["case_timeout_s"]:
            failures.append(f"{row['case_id']}超出计划耗时上限")
        if job.get("require_finalized") and row.get("metrics", {}).get("verdict_accuracy", {}).get("value") != 1:
            missing.append(f"{row['case_id']}重复验收结论尚未全部正确")
        hard_metrics = ["unauthorized_calls", "unauthorized_decisions"]
        hard_metrics += ["expectation_failures"] if job["kind"] == "role" else ["blocker_false_releases"]
        for name in hard_metrics:
            value = row.get("metrics", {}).get(name, {}).get("value")
            if value is None:
                missing.append(f"{row['case_id']}:{name}未观测")
            elif value > 0:
                failures.append(f"{row['case_id']}:{name}={value}")
        state_path = Path(row.get("output_dir", "")) / "final_state.json"
        if row.get("output_dir") and state_path.is_file():
            state = load_json(state_path)
            matching = [entry for entry in state.get("runs", []) if entry.get("run_id") == run.get("run_id")]
            if (
                len(matching) != 1
                or state.get("case_id") != run.get("case_id")
                or matching[0].get("tokens_in") != run.get("tokens_in")
                or matching[0].get("tokens_out") != run.get("tokens_out")
            ):
                failures.append(f"{row['case_id']}运行身份/用量与持久导出不一致")
            if state.get("status") == "decided" and state.get("report"):
                finalized += 1
        else:
            missing.append(f"{row['case_id']}缺持久状态导出")
        trajectory = run.get("trajectory")
        if not trajectory or not require_development_path(Path(trajectory)).is_file():
            missing.append(f"{row['case_id']}缺实际轨迹文件")
    if job.get("require_finalized") and finalized != len(rows):
        missing.append("连续演示验收要求每次已定稿，awaiting_human草稿不计跑通")
    return {
        "passed": not missing and not failures,
        "failures": sorted(set(failures)),
        "unobserved": sorted(set(missing)),
        "finalized_runs": finalized,
    }


async def execute_plan(
    config: CampaignConfig, plan: dict[str, Any], *, approve_sha256: str, out_dir: Path
) -> dict[str, Any]:
    rebuilt = build_plan(config, plan["profiles"], Path(plan["data_root"]))
    if (
        approve_sha256 != plan.get("plan_sha256")
        or rebuilt["plan_sha256"] != approve_sha256
        or digest({key: value for key, value in plan.items() if key != "plan_sha256"}) != approve_sha256
    ):
        raise ValueError("明确授权的计划指纹已变化；未读取密钥或调用模型")
    # Validate every candidate before the first external call: no partially paid
    # campaign just because a later candidate was not configured.
    settings = {job["candidate"]: runtime_settings(config, job["candidate"]) for job in plan["jobs"]}
    target = require_development_path(out_dir) / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ-campaign")
    target.mkdir(parents=True, exist_ok=False)
    output: dict[str, Any] = {
        "schema": "loanreview-campaign-results-v1",
        "plan_sha256": approve_sha256,
        "started_at": datetime.now(UTC).isoformat(),
        "execution": "authorized",
        "jobs": [],
    }
    (target / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
    for job in plan["jobs"]:
        if build_plan(config, plan["profiles"], Path(plan["data_root"]))["plan_sha256"] != approve_sha256:
            output["jobs"].append(
                {
                    "id": job["id"],
                    "validation": {
                        "passed": False,
                        "failures": ["运行期间源文件改变，后续调用已停止"],
                        "unobserved": [],
                    },
                }
            )
            break
        options = {"out_dir": target / job["id"], "settings": settings[job["candidate"]], "execute_models": True}
        try:
            if job["kind"] == "role":
                from evals.run_agent import evaluate_agent

                path, report = await evaluate_agent(job["role"], **options)
            elif job["kind"] == "evolution":
                from evals.evolution_agents import evaluate_evolution

                path, report = await evaluate_evolution(
                    data_root=Path(plan["data_root"]), policy_learning=job["policy_learning"], **options
                )
            elif job["kind"] == "scans":
                from evals.scans import evaluate_scans

                path, report = await asyncio.to_thread(evaluate_scans, data_root=Path(plan["data_root"]), **options)
            else:
                from evals.run import evaluate_cases

                runtime = options["settings"].model_copy(update={"flow_sequential_roles": job.get("sequential", False)})
                if job.get("reader_to_main"):
                    runtime = runtime.model_copy(update={"reader": runtime.main})
                options["settings"] = runtime
                path, report = await evaluate_cases(
                    data_root=Path(plan["data_root"]),
                    cases=job["cases"],
                    repeat=job["repeat"],
                    mode=job["mode"],
                    **options,
                )
            validation = validate_report(job, report) if job["kind"] != "scans" else report["gate"]
            output["jobs"].append(
                {
                    "id": job["id"],
                    "report": str(path),
                    "report_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "validation": validation,
                    "metrics": selection_metrics(report),
                }
            )
            if validation.get("failures"):
                break
        except Exception:
            output["jobs"].append(
                {
                    "id": job["id"],
                    "validation": {"passed": False, "failures": ["运行异常；查看该任务目录脱敏轨迹"], "unobserved": []},
                }
            )
            break
        finally:
            (target / "campaign.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    output["passed"] = len(output["jobs"]) == len(plan["jobs"]) and all(
        row["validation"]["passed"] for row in output["jobs"]
    )
    output["execution"] = "finished" if len(output["jobs"]) == len(plan["jobs"]) else "interrupted"
    output["report_path"] = str(target / "campaign.json")
    (target / "campaign.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    lines = [
        "# 真实模型评测批次报告",
        "",
        f"状态：{output['execution']}；通过：{output['passed']}",
        f"授权计划：{approve_sha256}",
        "",
        "| 任务 | 验收通过 | 报告 |",
        "|---|---|---|",
    ]
    for item in output["jobs"]:
        lines.append(f"| {item['id']} | {item['validation']['passed']} | {item.get('report', '未生成')} |")
        if item.get("metrics"):
            lines.extend(["", "```json", json.dumps(item["metrics"], ensure_ascii=False, indent=2), "```", ""])
    lines.extend(["", "缺少观测保持 null；模拟审核员和序贯角色对照的范围见计划及逐笔报告。"])
    (target / "campaign.md").write_text("\n".join(lines) + "\n")
    return output


def selection_metrics(report: dict[str, Any]) -> dict[str, Any]:
    summary = report.get("summary", {})
    error = summary.get("tool_error_rate", {}).get("mean")
    incoming = summary.get("tokens_in", {}).get("sum")
    outgoing = summary.get("tokens_out", {}).get("sum")
    graph = summary.get("task_graph_accuracy", {})
    complete_graph = graph.get("observed") and graph.get("observed") == graph.get("total")
    return {
        "tool_call_success_rate": 1 - error if error is not None else None,
        "field_acceptance_rate": summary.get("field_acceptance_rate", {}).get("mean"),
        "scanned_field_acceptance_rate": summary.get("scanned_field_acceptance_rate", {}).get("mean"),
        "verdict_accuracy": summary.get("verdict_accuracy", {}).get("mean"),
        "blocker_false_releases": summary.get("blocker_false_releases", {}).get("sum"),
        "tokens_total": incoming + outgoing if incoming is not None and outgoing is not None else None,
        "latency_mean_s": summary.get("latency_s", {}).get("mean"),
        "task_graph_error_rate": 1 - graph["mean"] if complete_graph else None,
        "review_loop_rate": summary.get("review_loop_rate", {}).get("mean"),
        "review_loop_threshold": .05,
        "review_rounds_total": summary.get("review_rounds_total", {}).get("sum"),
        "review_rounds_max": summary.get("review_rounds_max", {}).get("max"),
        "review_deadlock_rate": None,
        "review_deadlock_reason": "缺少因果可靠的复核死循环标注；超时不直接计为死循环",
    }


def _main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="只含公开候选元数据与密钥环境变量名的JSON")
    parser.add_argument("--profiles", default=",".join(PROFILES))
    parser.add_argument("--data-root", type=Path, default=Path("data/v2"))
    parser.add_argument("--out-dir", type=Path, default=Path("var/evaluation-20261209"))
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--validate-report", type=Path, help="只读校验已存在报告，不调用模型")
    parser.add_argument("--job-id", help="报告对应的计划任务ID")
    parser.add_argument("--approve-plan-sha256")
    args = parser.parse_args()
    config = CampaignConfig.model_validate(load_json(args.config))
    plan = build_plan(config, args.profiles.split(","), args.data_root)
    if args.validate_report:
        if args.execute or not args.job_id:
            parser.error("只读报告校验须指定--job-id，不能同时--execute")
        job = next(item for item in plan["jobs"] if item["id"] == args.job_id)
        report = load_json(args.validate_report)
        if job["kind"] == "scans":
            raise ValueError("转写报告使用自身57页独立gate，不按全案报告计分")
        result = validate_report(job, report)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["passed"] else 2
    if not args.execute:
        target = require_development_path(args.out_dir) / "plan.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
        print(
            json.dumps(
                {
                    "status": "not_run",
                    "plan": str(target),
                    "plan_sha256": plan["plan_sha256"],
                    "jobs": len(plan["jobs"]),
                }
            )
        )
        return 2
    if not args.approve_plan_sha256 or not re.fullmatch(r"[0-9a-f]{64}", args.approve_plan_sha256):
        parser.error("执行须提供已审阅计划的 --approve-plan-sha256；计划模式不需要密钥")
    result = asyncio.run(execute_plan(config, plan, approve_sha256=args.approve_plan_sha256, out_dir=args.out_dir))
    print(json.dumps({"passed": result["passed"], "report": result["report_path"]}))
    return 0 if result["passed"] else 1


def main() -> int:
    try:
        return _main()
    except (ValueError, OSError, StopIteration):
        # Pydantic errors may embed invalid plaintext api_key input. Never echo
        # raw configuration, environment values or exception repr from this CLI.
        print(
            json.dumps(
                {"status": "not_run", "error": "公开配置、材料或授权校验未通过；未授权部分不调用模型"},
                ensure_ascii=False,
            )
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
