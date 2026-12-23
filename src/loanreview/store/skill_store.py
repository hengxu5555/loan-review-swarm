"""Human-approved method notes with immutable history and per-run snapshots."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import TYPE_CHECKING

from sqlmodel import Session, select

from loanreview.schemas import HumanDecision, SkillExperience, SkillExperienceChange, SkillExperienceSnapshot
from loanreview.schemas.common import utcnow
from loanreview.store.db import transaction
from loanreview.store.models import (
    DecisionRow,
    FindingRow,
    RunRow,
    SkillExperienceRow,
    SkillExperienceSnapshotRow,
)

if TYPE_CHECKING:
    from loanreview.store.repository import Repository


def initialize(repo: Repository) -> None:
    with repo.engine.begin() as connection:
        for table in ("skill_experiences", "skill_experience_snapshots"):
            for action in ("UPDATE", "DELETE"):
                connection.exec_driver_sql(
                    f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{action.lower()} "
                    f"BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'append-only skill audit'); END"
                )


def records(session: Session, *, skill_id: str | None = None, history: bool = False) -> list[SkillExperience]:
    rows = session.exec(select(SkillExperienceRow).order_by(SkillExperienceRow.id, SkillExperienceRow.version)).all()
    values = [
        SkillExperience.model_validate_json(row.payload) for row in rows if skill_id is None or row.skill_id == skill_id
    ]
    if history:
        return values
    latest = {value.id: value for value in values}
    return sorted(latest.values(), key=lambda value: value.updated_at, reverse=True)


def list_records(repo: Repository, skill_id: str | None = None, history: bool = False) -> list[SkillExperience]:
    with Session(repo.engine) as session:
        return records(session, skill_id=skill_id, history=history)


def history_for(repo: Repository, experience_id: str) -> list[SkillExperience]:
    items = [item for item in list_records(repo, history=True) if item.id == experience_id]
    if not items:
        raise KeyError("方法经验不存在")
    return items


def save(session: Session, item: SkillExperience) -> None:
    session.add(
        SkillExperienceRow(
            id=item.id,
            version=item.version,
            skill_id=item.skill_id,
            status=item.status,
            payload=item.model_dump_json(),
        )
    )


def propose_sdk(
    repo: Repository,
    run_id: str,
    skill_id: str,
    context: str,
    change: SkillExperienceChange | dict,
    source: str = "sdk",
    score: float | None = None,
) -> SkillExperience:
    if source != "sdk":
        raise ValueError("内部SDK入口只能创建真实SDK来源的草案")
    with transaction(repo.engine) as session:
        run = session.get(RunRow, run_id)
        if run is None or run.mode not in {"swarm", "agents"} or run.status not in {"running", "completed"}:
            raise ValueError("SDK经验必须引用真实蜂群运行")
        now = utcnow()
        item = SkillExperience.model_validate(
            {
                "id": uuid.uuid4().hex,
                "skill_id": skill_id,
                "source": "sdk",
                "run_id": run_id,
                "case_id": run.case_id,
                "context": context,
                "change": change,
                "score": score,
                "actor": "SDK经验回调",
                "reason": "SDK提出的方法草案，等待人工审批",
                "created_at": now,
                "updated_at": now,
            }
        )
        save(session, item)
        repo._event(
            session,
            run.case_id,
            "SDK方法经验草案待审批",
            run_id=run_id,
            kind="skill",
            detail={"experience_id": item.id, "skill_id": skill_id},
        )
        return item


def decision_sources(repo: Repository) -> list[dict]:
    with Session(repo.engine) as session:
        rows = session.exec(select(DecisionRow)).all()
        result = []
        for row in rows:
            decision = HumanDecision.model_validate_json(row.payload)
            finding = session.get(FindingRow, decision.finding_id)
            if finding is None or not session.get(RunRow, finding.run_id):
                continue
            result.append(
                {
                    "decision_id": decision.decision_id,
                    "case_id": decision.case_id,
                    "run_id": finding.run_id,
                    "check_id": finding.check_id,
                    "reviewer": decision.reviewer,
                    "comment": decision.comment,
                    "at": decision.at.isoformat(),
                }
            )
        return sorted(result, key=lambda item: item["at"], reverse=True)


def propose_decision(
    repo: Repository,
    decision_id: str,
    skill_id: str,
    change: SkillExperienceChange | dict,
) -> SkillExperience:
    with transaction(repo.engine) as session:
        row = session.get(DecisionRow, decision_id)
        if row is None:
            raise KeyError("人工裁决来源不存在")
        decision = HumanDecision.model_validate_json(row.payload)
        finding = session.get(FindingRow, decision.finding_id)
        if finding is None or not session.get(RunRow, finding.run_id):
            raise ValueError("裁决缺少可追溯的审核运行")
        now = utcnow()
        item = SkillExperience.model_validate(
            {
                "id": uuid.uuid4().hex,
                "skill_id": skill_id,
                "source": "human_decision",
                "run_id": finding.run_id,
                "case_id": decision.case_id,
                "decision_id": decision_id,
                "context": f"人工裁决 {decision_id}；检查 {finding.check_id}；动作 {decision.action}；"
                f"原始说明：{decision.comment}",
                "change": change,
                "actor": "本地人工起草",
                "reason": "根据已有真实人工裁决起草方法建议，等待独立审批",
                "created_at": now,
                "updated_at": now,
            }
        )
        save(session, item)
        repo._event(
            session,
            decision.case_id,
            "人工方法经验草案待审批",
            run_id=finding.run_id,
            kind="skill",
            detail={"experience_id": item.id, "decision_id": decision_id},
        )
        return item


def transition_experience(
    repo: Repository,
    experience_id: str,
    action: str,
    reviewer: str,
    reason: str,
    expected_version: int,
) -> SkillExperience:
    from .repository import Conflict

    transitions = {
        "approve": ("proposed", "active"),
        "reject": ("proposed", "rejected"),
        "retire": ("active", "retired"),
        "activate": ("retired", "active"),
    }
    if action not in transitions:
        raise ValueError("未知的方法经验审批动作")
    with transaction(repo.engine) as session:
        latest = next((item for item in records(session) if item.id == experience_id), None)
        if latest is None:
            raise KeyError("方法经验不存在")
        before, after = transitions[action]
        if latest.version != expected_version or latest.status != before:
            raise Conflict("方法经验已被处理或版本过期，请刷新后再操作")
        if after == "active":
            active = [item for item in records(session, skill_id=latest.skill_id) if item.status == "active"]
            if (
                len(active) >= 20
                or sum(len(item.change.content) for item in active) + len(latest.change.content) > 16000
            ):
                raise Conflict("该角色已批准经验超过20条或16000字符上限，请先停用不再需要的内容")
        updated = SkillExperience.model_validate(
            {
                **latest.model_dump(),
                "status": after,
                "version": latest.version + 1,
                "actor": reviewer,
                "reason": reason,
                "updated_at": utcnow(),
            }
        )
        save(session, updated)
        title = {"approve": "批准", "reject": "拒绝", "retire": "停用", "activate": "重新批准"}[action]
        repo._event(
            session,
            updated.case_id,
            f"方法经验已{title}",
            run_id=updated.run_id,
            kind="skill",
            detail={"experience_id": updated.id, "version": updated.version, "actor": reviewer, "reason": reason},
        )
        return updated


def freeze(session: Session, run: RunRow) -> SkillExperienceSnapshot:
    items = [item for item in records(session) if item.status == "active"]
    payload = json.dumps([item.model_dump(mode="json") for item in items], ensure_ascii=False, sort_keys=True)
    snapshot = SkillExperienceSnapshot(
        run_id=run.run_id,
        case_id=run.case_id,
        created_at=utcnow(),
        content_hash=hashlib.sha256(payload.encode()).hexdigest(),
        items=items,
    )
    session.add(SkillExperienceSnapshotRow(run_id=run.run_id, payload=snapshot.model_dump_json()))
    return snapshot


def snapshot_for(repo: Repository, run_id: str) -> SkillExperienceSnapshot:
    with Session(repo.engine) as session:
        run = session.get(RunRow, run_id)
        if run is None:
            raise KeyError("审核运行不存在")
        row = session.get(SkillExperienceSnapshotRow, run_id)
        if row is None:
            raise KeyError("旧运行未保存方法经验快照，不回退当前经验")
        return SkillExperienceSnapshot.model_validate_json(row.payload)


def approved(repo: Repository, skill_id: str | None = None, run_id: str | None = None) -> list[SkillExperience]:
    items = snapshot_for(repo, run_id).items if run_id is not None else list_records(repo)
    return [item for item in items if item.status == "active" and (skill_id is None or item.skill_id == skill_id)]
