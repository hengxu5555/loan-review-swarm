"""Approved assets copied with auditable sources; no shared grants or source-case facts."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Literal

from fastapi import Request
from pydantic import Field
from sqlmodel import Session

from loanreview.policy.store import validate_activation
from loanreview.review.engine import evaluate_facts
from loanreview.rules import registry
from loanreview.schemas import HumanDecision, Policy, SkillExperienceChange
from loanreview.store.db import transaction
from loanreview.store.models import DecisionRow, FindingRow, PolicyRow, RunRow, SkillExperienceRow

from .contracts import Input, Review
from .errors import error
from .manager import Manager, Run, digest, now, write_json


class Version(Input):
    expected_version: int = Field(ge=1)


class DraftExperience(Input):
    decision_id: str
    skill_id: str
    change: SkillExperienceChange


def provenance(run: Run) -> dict:
    path = run.home / "inherited-assets.json"
    return json.loads(path.read_text()) if path.is_file() else {"policies": [], "experiences": []}


def policy_proof(manager: Manager, source: Run, policy: Policy) -> dict:
    proof = next(
        (
            item
            for item in provenance(source)["policies"]
            if item["policy_id"] == policy.policy_id and item["version"] == policy.version
        ),
        None,
    )
    origin = manager.own(source.owner, proof["origin_run_id"]) if proof else source
    repo = manager.repository(origin)
    match = next((item for item in repo.policies() if item.policy_id == policy.policy_id), None)
    if (
        match is None
        or match.status != "ACTIVE"
        or match.version != policy.version
        or match.model_dump(exclude={"hit_count"}) != policy.model_dump(exclude={"hit_count"})
    ):
        raise ValueError("复用口径的来源批准已失效或版本不一致")
    validate_activation(policy, registry.all_specs()[policy.check_id])
    with Session(repo.engine) as session:
        repo._validate_policy_sources(session, policy)
        decisions = [
            HumanDecision.model_validate_json(session.get(DecisionRow, did).payload).model_dump(mode="json")
            for did in policy.source_decision_ids
        ]
        findings = [json.loads(session.get(FindingRow, decision["finding_id"]).payload) for decision in decisions]
    return {
        "policy_id": policy.policy_id,
        "version": policy.version,
        "origin_run_id": origin.summary["id"],
        "approved_by": policy.approved_by,
        "approved_at": str(policy.approved_at),
        "content_sha256": digest(policy.model_dump_json(exclude={"hit_count"})),
        "source_decisions": decisions,
        "source_findings": findings,
    }


def inherit_assets(manager: Manager, target: Run, source: Run) -> None:
    if source.owner != target.owner or source.summary["status"] in {"queued", "running", "cancelled", "failed"}:
        raise ValueError("仅可复用同会话已完成审查的批准资产")
    if source.task and not source.task.done():
        raise ValueError("来源运行仍活动，请结束后再复用")
    source_repo, target_repo = manager.repository(source), manager.repository(target)
    # Current heads only: drafts and retired versions never enter a new run snapshot.
    policies = [item for item in source_repo.policies() if item.status == "ACTIVE"]
    policy_sources = [policy_proof(manager, source, policy) for policy in policies]
    experiences = [item for item in source_repo.skill_experiences() if item.status == "active"]
    histories, experience_sources = [], []
    previous = provenance(source)
    for item in experiences:
        old = next((p for p in previous["experiences"] if p["id"] == item.id), None)
        origin = manager.own(source.owner, old["origin_run_id"]) if old else source
        origin_repo = manager.repository(origin)
        actual = origin_repo.skill_experience(item.id)
        if actual.status != "active" or actual.version != item.version or actual != item:
            raise ValueError("方法经验来源版本已失效")
        with Session(origin_repo.engine) as session:
            run = session.get(RunRow, actual.run_id)
            if run is None or run.case_id != actual.case_id or run.mode not in {"agents", "swarm"}:
                raise ValueError("方法经验没有可追溯的来源运行")
            if actual.source == "human_decision":
                decision = session.get(DecisionRow, actual.decision_id)
                if decision is None or decision.case_id != actual.case_id:
                    raise ValueError("方法经验没有可追溯的人工裁决")
        histories.extend(origin_repo.skill_experience_history(item.id))
        experience_sources.append(
            {
                "id": item.id,
                "version": item.version,
                "origin_run_id": origin.summary["id"],
                "source": item.source,
                "decision_id": item.decision_id,
                "content_sha256": digest(item.model_dump_json()),
            }
        )
    with transaction(target_repo.engine) as session:
        for policy in policies:
            session.add(
                PolicyRow(
                    policy_id=policy.policy_id,
                    version=policy.version,
                    status=policy.status,
                    payload=policy.model_dump_json(),
                )
            )
        for item in histories:
            session.add(
                SkillExperienceRow(
                    id=item.id,
                    version=item.version,
                    skill_id=item.skill_id,
                    status=item.status,
                    payload=item.model_dump_json(),
                )
            )
    write_json(
        target.home / "inherited-assets.json",
        {
            "source_run_id": source.summary["id"],
            "at": now(),
            "policies": policy_sources,
            "experiences": experience_sources,
        },
    )
    manager.emit(
        target,
        "approved_assets_inherited",
        "已载入同会话批准资产，等待本次运行冻结",
        {"policy_count": len(policies), "experience_count": len(experiences), "source_run_id": source.summary["id"]},
    )


def evaluation_index(folder: Path) -> dict[str, tuple[Path, dict]]:
    result = {}
    for path in sorted(folder.rglob("*.json")) if folder.is_dir() else []:
        if (
            path.name not in {"report.json", "comparison.json"}
            or path.is_symlink()
            or "test" in path.relative_to(folder).parts
            or not path.resolve().is_relative_to(folder.resolve())
            or path.stat().st_size > 10_000_000
        ):
            continue
        try:
            value = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(value, dict) or value.get("split") not in {"dev", "evolution"}:
            continue
        if path.name == "comparison.json" and (
            value.get("schema") != "loanreview-evaluation-v2" or value.get("scope") != "orchestration-comparison-v2"
        ):
            continue
        key = hashlib.sha256(str(path.relative_to(folder)).encode()).hexdigest()[:20]
        result[key] = (path, value)
    return result


def register_assets(app, manager, own):
    @app.get("/api/v2/runs/{rid}/replay")
    async def replay(request: Request, rid: str):
        run = own(request, rid)
        if run.summary["status"] == "queued" or (run.task and not run.task.done()):
            raise error(409, "RUN_ACTIVE", "活动运行不能标记为录制回放，请查看实时页面")
        return {
            "run": manager.view(run),
            "events": list(run.events),
            "readonly": True,
            "recorded_at": run.summary.get("finished_at") or run.summary["updated_at"],
        }

    @app.get("/api/v2/runs/{rid}/policies")
    def policies(request: Request, rid: str):
        items = manager.repository(own(request, rid)).policies()
        return {"items": items, "count": len(items)}

    @app.get("/api/v2/runs/{rid}/assets-provenance")
    def asset_provenance(request: Request, rid: str):
        return provenance(own(request, rid))

    @app.post("/api/v2/runs/{rid}/policies/{pid}/activate")
    async def activate(request: Request, rid: str, pid: str, body: Version):
        run = own(request, rid)
        await manager.refresh(run)
        policy = next((p for p in manager.repository(run).policies() if p.policy_id == pid), None)
        if policy is None:
            raise error(404, "POLICY_NOT_FOUND", "口径不存在")
        if policy.version != body.expected_version or policy.status != "PROPOSED":
            raise error(409, "POLICY_CHANGED", "口径已更新或已处理，请刷新")
        pending = manager.challenge(run, "policy_activate", {"policy_id": pid})
        manager.emit(run, "confirmation_required", "口径生效需逐次人工确认", {"confirmation": pending.view})
        return pending.view

    @app.post("/api/v2/runs/{rid}/policies/{pid}/retire")
    async def retire(request: Request, rid: str, pid: str, body: Review):
        run = own(request, rid)
        repo = manager.repository(run)
        value = repo.set_policy_status(pid, "RETIRED", body.reviewer, body.expected_version)
        manager.emit(
            run,
            "policy_retired",
            "审核员已退役口径",
            {"policy_id": pid, "version": value.version, "reviewer": body.reviewer, "reason": body.reason},
        )
        return value

    @app.post("/api/v2/runs/{rid}/policies/{pid}/dry-run")
    def dry_run(request: Request, rid: str, pid: str):
        source = own(request, rid)
        policy = next((p for p in manager.repository(source).policies() if p.policy_id == pid), None)
        if policy is None:
            raise error(404, "POLICY_NOT_FOUND", "口径不存在")
        validate_activation(policy, registry.all_specs()[policy.check_id])
        candidate = policy.model_copy(update={"status": "ACTIVE", "approved_by": "仅影响预览，不保存"})
        items = []
        for run in list(manager.runs.values()):
            if run.owner != source.owner or not run.summary["case_id"]:
                continue
            repo = manager.repository(run)
            facts = repo.facts(run.summary["case_id"])
            with Session(repo.engine) as session:
                row = session.get(RunRow, run.summary.get("sdk_run_id"))
                if row is None:
                    continue
                frozen = [Policy.model_validate(item) for item in json.loads(row.policy_snapshot)]
            before = {(f.check_id, f.subject_key): f for f in evaluate_facts(facts, frozen, client=None)}
            revised = [p for p in frozen if p.policy_id != pid] + [candidate]
            for finding in evaluate_facts(facts, revised, client=None):
                if finding.check_id != policy.check_id:
                    continue
                old = before.get((finding.check_id, finding.subject_key))
                if old:
                    items.append(
                        {
                            "run_id": run.summary["id"],
                            "case_id": run.summary["case_id"],
                            "before": old.status,
                            "after": finding.status,
                            "changed": old.status != finding.status,
                            "check_id": finding.check_id,
                            "subject_key": finding.subject_key,
                        }
                    )
        return {
            "items": items,
            "count": len(items),
            "scope": "session_history",
            "limitation": "本会话已登记事实＋各自运行冻结口径，只读保守重算；未调用模型，不代表未来案件实际效果。",
        }

    @app.get("/api/v2/runs/{rid}/experiences")
    def experiences(request: Request, rid: str):
        items = manager.repository(own(request, rid)).skill_experiences()
        return {"items": items, "count": len(items)}

    @app.get("/api/v2/runs/{rid}/experiences/decision-sources")
    def sources(request: Request, rid: str):
        items = manager.repository(own(request, rid)).skill_decision_sources()
        return {"items": items, "count": len(items)}

    @app.post("/api/v2/runs/{rid}/experiences/from-decision")
    async def draft_experience(request: Request, rid: str, body: DraftExperience):
        run = own(request, rid)
        return manager.repository(run).propose_skill_from_decision(body.decision_id, body.skill_id, body.change)

    @app.get("/api/v2/runs/{rid}/experiences/{eid}/history")
    def history(request: Request, rid: str, eid: str):
        items = manager.repository(own(request, rid)).skill_experience_history(eid)
        return {"items": items, "count": len(items)}

    @app.post("/api/v2/runs/{rid}/experiences/{eid}/{action}")
    async def review_experience(
        request: Request, rid: str, eid: str, action: Literal["approve", "reject", "retire", "activate"], body: Review
    ):
        run = own(request, rid)
        value = manager.repository(run).review_skill_experience(
            eid, action, body.reviewer, body.reason, body.expected_version
        )
        manager.emit(
            run,
            "experience_reviewed",
            "方法经验审批已记录",
            {"experience_id": eid, "action": action, "version": value.version, "reviewer": body.reviewer},
        )
        return value

    @app.get("/api/v2/evaluations")
    def evaluations():
        items = []
        for key, (_, report) in evaluation_index(manager.config.reports_dir).items():
            cases = report.get("cases", [])
            cases = [row for row in cases if isinstance(row, dict)] if isinstance(cases, list) else []
            scope = report.get("scope", "")
            kind = (
                "comparison"
                if scope == "orchestration-comparison-v2"
                else ("evolution" if report.get("split") == "evolution" else "evaluation")
            )
            model_executed = any(row.get("run", {}).get("model_executed") is True for row in cases)
            if kind == "comparison":
                model_executed = report.get("execution") == "actual_sdk"
            provenance = report.get("provenance", {})
            models = provenance.get("models")
            if kind == "comparison":
                models = {mode: data.get("models") for mode, data in provenance.items() if isinstance(data, dict)}
            items.append(
                {
                    "id": key,
                    "kind": kind,
                    "label": scope or report.get("mode") or "本地评测",
                    "source": f"/api/v2/evaluations/{key}",
                    "profile": report.get("profile", report.get("mode", "")),
                    "policy_learning": report.get("policy_learning"),
                    "model_executed": model_executed,
                    "models": models,
                    "created_at": report.get("created_at"),
                    "sample_count": len({row.get("case_id") for row in cases if row.get("case_id")}),
                    "run_count": len(cases),
                    "metrics": report.get("summary", report.get("metrics", {})),
                    "limitations": report.get("limitations", []),
                    "execution": report.get("execution", "unknown"),
                    "manual_trajectory": report.get("manual_trajectory"),
                    "cases": [
                        {
                            name: row.get(name)
                            for name in (
                                "case_id",
                                "repeat",
                                "run",
                                "metrics",
                                "initial_manual_counts",
                                "manual_counts",
                                "policies_before",
                                "policies_after",
                                "frozen_policy_versions",
                            )
                        }
                        for row in cases
                    ],
                }
            )
        return {"items": items, "count": len(items)}

    @app.get("/api/v2/evaluations/{eid}")
    def evaluation(eid: str):
        choice = evaluation_index(manager.config.reports_dir).get(eid)
        if choice is None:
            raise error(404, "EVALUATION_NOT_FOUND", "开发评测报告不存在")
        return choice[1]

    @app.post("/api/v2/runs/{rid}/reset")
    async def reset(request: Request, rid: str):
        run = own(request, rid)
        # Guard the exact generated directory. Never accept an LR_HOME/path from HTTP.
        expected = manager.home / "sessions" / run.owner / "runs" / rid
        if (
            run.home != expected
            or not run.home.resolve().is_relative_to(manager.home)
            or any(path.is_symlink() for path in [run.home, *run.home.parents] if path != manager.home)
        ):
            raise error(409, "UNSAFE_RESET", "隔离目录校验失败，拒绝删除")
        marker = json.loads((run.home / "run.json").read_text())
        if marker["owner"] != run.owner or marker["summary"]["id"] != rid:
            raise error(409, "UNSAFE_RESET", "运行清单不匹配，拒绝删除")
        run.resetting = True
        try:
            await manager.cancel(run)
            if run.active_requests:
                await run.requests_drained.wait()
            if run.repo:
                run.repo.engine.dispose()
            manager.runs.pop(rid)
            shutil.rmtree(run.home)
        finally:
            run.resetting = False
        return {"reset": True, "id": rid}
