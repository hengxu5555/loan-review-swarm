"""Run-scoped grants and isolated MCP staging. Credentials are stored as hashes."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from typing import TYPE_CHECKING

from sqlmodel import Session, select

from loanreview.mcp_server.guards import MEMBERS, Principal
from loanreview.schemas import CaseFacts, Finding, Policy, ReviewReport
from loanreview.store.db import transaction
from loanreview.store.finding_repo import append_finding, current_findings
from loanreview.store.models import CaseRow, DocumentRow, FindingRow, HumanQueueRow, PolicyRow, RunRow, SwarmGrantRow

if TYPE_CHECKING:
    from loanreview.store.repository import Repository


def stage_repository(repo: Repository, run_id: str) -> Repository:
    from loanreview.store.repository import Repository

    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("无效运行编号")
    root = (repo.settings.var_dir / "swarm_runs" / run_id).resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    config = repo.settings.model_copy(update={"db_url": f"sqlite:///{root / 'stage.db'}", "var_dir": root})
    stage = Repository(config)
    os.chmod(root / "stage.db", 0o600)
    return stage


def issue(repo: Repository, run_id: str, members: list[str]) -> dict[str, str]:
    if not members or len(members) != len(set(members)) or set(members) - MEMBERS:
        raise ValueError("无效蜂群成员")
    stage = stage_repository(repo, run_id)
    tokens = {member: secrets.token_urlsafe(48) for member in members}
    with transaction(repo.engine) as session:
        run = session.get(RunRow, run_id)
        if run is None or run.status != "running" or run.mode != "swarm":
            raise ValueError("运行未处于蜂群审核阶段")
        if session.exec(select(SwarmGrantRow).where(SwarmGrantRow.run_id == run_id)).first():
            raise ValueError("运行已经发放过凭据")
        case = repo._case(session, run.case_id)
        if hashlib.sha256(case.facts_json.encode()).hexdigest() != run.facts_hash:
            raise ValueError("事实快照已变化")
        with transaction(stage.engine) as target:
            target.add(CaseRow(**{**case.model_dump(), "status": "reviewing"}))
            target.add(RunRow(**run.model_dump()))
            for doc in session.exec(select(DocumentRow).where(DocumentRow.case_id == run.case_id)).all():
                target.add(DocumentRow(**doc.model_dump()))
            for raw in json.loads(run.policy_snapshot):
                policy = Policy.model_validate(raw)
                target.add(
                    PolicyRow(
                        policy_id=policy.policy_id,
                        version=policy.version,
                        status=policy.status,
                        payload=policy.model_dump_json(),
                    )
                )
        for member, token in tokens.items():
            session.add(
                SwarmGrantRow(
                    token_hash=hashlib.sha256(token.encode()).hexdigest(),
                    run_id=run_id,
                    case_id=run.case_id,
                    actor=member,
                    expires_at=time.time() + 24 * 3600,
                )
            )
    return tokens


def resolve(repo: Repository, token: str) -> Principal | None:
    with Session(repo.engine) as session:
        row = session.get(SwarmGrantRow, hashlib.sha256(token.encode()).hexdigest())
        if row is None or row.revoked or row.expires_at <= time.time():
            return None
        run = session.get(RunRow, row.run_id)
        if run is None or run.mode != "swarm" or run.status not in {"running", "completed"}:
            return None
        case = repo._case(session, row.case_id)
        if case.status == "decided":
            return None
        return Principal(row.actor, row.case_id, row.run_id)


def routed(repo: Repository, principal: Principal) -> Repository:
    if principal.run_id is None:
        return repo
    with Session(repo.engine) as session:
        run = session.get(RunRow, principal.run_id)
        if run is None or run.case_id != principal.case_id or run.mode != "swarm":
            raise PermissionError("蜂群运行不匹配")
        if run.status == "running":
            return stage_repository(repo, run.run_id)
        if run.status == "completed":
            return repo
        raise PermissionError("蜂群运行已结束")


def revoke(repo: Repository, run_id: str) -> None:
    with transaction(repo.engine) as session:
        for row in session.exec(select(SwarmGrantRow).where(SwarmGrantRow.run_id == run_id)).all():
            row.revoked = True
            session.add(row)


def complete(repo: Repository, run_id: str) -> None:
    from loanreview.policy.apply import apply_policies
    from loanreview.review.conditions import validate_condition_update
    from loanreview.review.engine import evaluate_facts
    from loanreview.rules import registry
    from loanreview.semantic import run_semantic

    stage = stage_repository(repo, run_id)
    with Session(repo.engine) as session:
        run = session.get(RunRow, run_id)
        if run is None or run.mode != "swarm" or run.status != "running":
            raise ValueError("蜂群运行已经结束")
        expected = repo.facts(run.case_id)
        policies = [Policy.model_validate(p) for p in json.loads(run.policy_snapshot)]
    # Freeze staging and refresh dependent conditions under the same write lock.
    with transaction(stage.engine) as session:
        row = stage._case(session, run.case_id)
        if row.status != "reviewing":
            raise ValueError("暂存审核已经封存")
        facts = CaseFacts.model_validate_json(row.facts_json)
        if facts.model_copy(update={"approval_conditions": expected.approval_conditions}) != expected:
            raise ValueError("蜂群不得修改抽取事实")
        validate_condition_update(expected, facts.approval_conditions)
        current = current_findings(session, run.case_id)
        if set(registry.all_specs()) - {f.check_id for f in current}:
            raise ValueError("蜂群检查覆盖不完整")
        expected_subjects = {(f.check_id, f.subject_key) for f in evaluate_facts(facts)}
        actual_subjects = {(f.check_id, f.subject_key) for f in current}
        if expected_subjects != actual_subjects:
            raise ValueError("蜂群逐对象检查覆盖不完整")
        previous = {(f.check_id, f.subject_key): f for f in current}
        queues = list(session.exec(select(HumanQueueRow).where(HumanQueueRow.case_id == run.case_id)).all())
        escalated = {(q.check_id, q.subject_key) for q in queues if q.resolved_by is None}
        for finding in run_semantic(facts, ["C-APR-002"], current, repo.settings.semantic_pass_threshold):
            key = (finding.check_id, finding.subject_key)
            # Explicit human escalation remains pending even when a dependency later passes.
            if key in escalated:
                continue
            old = previous[key]
            finding.supersedes = old.finding_id
            chain = apply_policies(finding, facts, policies, registry.all_specs()[finding.check_id])
            for item in chain:
                item.annotations = old.annotations
            volatile = {"finding_id", "supersedes", "created_at"}
            if chain[-1].model_dump(exclude=volatile) == old.model_dump(exclude=volatile):
                continue
            for item in chain:
                append_finding(session, item, "swarm-condition-refresh")
        findings = [
            Finding.model_validate_json(f.payload)
            for f in session.exec(select(FindingRow).where(FindingRow.case_id == run.case_id)).all()
        ]
        summary = ReviewReport.model_validate_json(row.report_json).summary if row.report_json else ""
        queues = [HumanQueueRow(**queue.model_dump()) for queue in queues]
        row.status = "decided"
        session.add(row)
    ordered: list[Finding] = []
    done: set[str] = set()
    while findings:
        ready = [f for f in findings if not f.supersedes or f.supersedes in done]
        if not ready:
            raise ValueError("暂存结论链不完整")
        for finding in ready:
            ordered.append(finding)
            done.add(finding.finding_id)
            findings.remove(finding)
    repo.finish_run(run_id, ordered, conditions=facts.approval_conditions, queues=queues, summary=summary)


def fallback(repo: Repository, run_id: str, reason: str) -> RunRow:
    revoke(repo, run_id)
    with transaction(repo.engine) as session:
        run = session.get(RunRow, run_id)
        if run is None or run.status != "running":
            raise ValueError("只能回退正在运行的审核")
        run.mode = "pipeline"
        run.error = reason[:300]
        case = repo._case(session, run.case_id)
        case.orchestration = "pipeline"
        session.add(case)
        session.add(run)
        repo._event(
            session,
            run.case_id,
            "蜂群未完成，回退本地审核",
            run_id=run_id,
            severity="warning",
            detail={"reason": reason[:300], "effective_mode": "pipeline"},
        )
        session.flush()
        session.expunge(run)
        return run


def usage(repo: Repository, run_id: str, input_tokens: int, output_tokens: int) -> None:
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("用量不能为负")
    over = False
    with transaction(repo.engine) as session:
        row = session.get(RunRow, run_id)
        if row is None:
            raise ValueError("运行不存在")
        row.tokens_in += input_tokens
        row.tokens_out += output_tokens
        over = row.tokens_in + row.tokens_out > repo.settings.swarm_token_budget
        session.add(row)
    if over:
        raise ValueError("蜂群超出令牌预算")
