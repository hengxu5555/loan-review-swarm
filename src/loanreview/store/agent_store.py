"""TL-R1 / ORC-R4: isolated agent-run identities and material registration."""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import time
import uuid
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlmodel import Session, SQLModel, select

from loanreview.mcp_server.agent_guards import AGENT_ROLES, AgentPrincipal
from loanreview.mcp_server.envelope import AgentToolError
from loanreview.schemas import CaseFacts
from loanreview.store.agent_models import AgentAuditRow, AgentCaseRow, AgentGrantRow, ToolConfirmationRow
from loanreview.store.db import transaction
from loanreview.store.models import CaseRow, DocumentRow, RunRow
from loanreview.store.repository import Repository, now


def initialize(repo: Repository) -> None:
    SQLModel.metadata.create_all(repo.engine)
    with repo.engine.begin() as conn:
        for action in ("UPDATE", "DELETE"):
            conn.exec_driver_sql(
                f"CREATE TRIGGER IF NOT EXISTS immutable_agent_audit_{action.lower()} "
                f"BEFORE {action} ON {AgentAuditRow.__tablename__} BEGIN SELECT RAISE(ABORT, 'append-only audit'); END"
            )


def open_agent_case(
    repo: Repository,
    path: str | Path,
    review_date: str | date | None = None,
    *,
    expected_case_id: str | None = None,
) -> str:
    """Register documents only. No heuristic/model fields or evaluation answers are loaded."""
    from loanreview.docs.ingest import load_agent_bundle

    initialize(repo)
    source = Path(path).expanduser().resolve()
    roots = [Path(p).expanduser().resolve() for p in repo.settings.lr_allowed_roots.split(":") if p.strip()]
    roots = roots or [(repo.settings.data_dir / name).resolve() for name in ("dev", "evolution")]
    if not source.is_dir() or not any(source.is_relative_to(root) for root in roots):
        raise AgentToolError("E_INVALID", "材料目录不在允许范围", "请使用LR_ALLOWED_ROOTS中的材料目录。")
    if "test" in source.parts:
        raise AgentToolError("E_INVALID", "开发入口不接受封存评测集", "请使用dev或evolution材料。")
    documents = source / "docs" if (source / "docs").is_dir() else source
    if documents.is_symlink():
        raise AgentToolError("E_INVALID", "材料目录不能是符号链接", "请提供真实材料目录。")
    files = sorted(p for p in documents.iterdir() if p.suffix.lower() in {".pdf", ".png", ".jpg", ".jpeg"})
    if not 1 <= len(files) <= 60:
        raise AgentToolError("E_LIMIT", "材料数量必须为1至60份", "请检查目录或拆分材料包。")
    digests = []
    total = 0
    for file in files:
        if file.is_symlink() or not file.is_file() or not file.resolve().is_relative_to(documents.resolve()):
            raise AgentToolError("E_INVALID", "材料文件路径无效", "请移除符号链接并使用普通文件。")
        size = file.stat().st_size
        total += size
        if size > 50 * 1024**2 or total > 200 * 1024**2:
            raise AgentToolError("E_LIMIT", "材料超过大小上限", "单文件不超过50MB，整包不超过200MB。")
        digests.append(hashlib.sha256(file.read_bytes()).hexdigest())
    fingerprint = hashlib.sha256(json.dumps(sorted(set(digests))).encode()).hexdigest()
    if isinstance(review_date, str):
        review_date = date.fromisoformat(review_date)
    if review_date is None:
        for name in ("manifest.json", "case.json"):
            metadata = source / name
            if metadata.is_file() and not metadata.is_symlink() and metadata.stat().st_size <= 65536:
                raw = json.loads(metadata.read_text())
                if isinstance(raw, dict) and isinstance(raw.get("review_date"), str):
                    review_date = date.fromisoformat(raw["review_date"])
                    break
    if review_date is None:
        raise AgentToolError(
            "E_INVALID", "材料缺少审核基准日", "传入review_date或在manifest.json中声明，不能用系统日期替代。"
        )
    with Session(repo.engine) as session:
        existing = session.exec(select(AgentCaseRow).where(AgentCaseRow.fingerprint == fingerprint)).first()
        if existing:
            if expected_case_id is not None and existing.case_id != expected_case_id:
                raise AgentToolError("E_ACTOR", "材料不属于本次绑定案件", "请使用运行时指定的材料路径。")
            if repo._case(session, existing.case_id).review_date != review_date.isoformat():
                raise AgentToolError(
                    "E_CONFLICT", "相同材料已按不同基准日立案", "请使用原案件基准日，勿覆盖已登记事实。"
                )
            return existing.case_id
    if expected_case_id is not None:
        raise AgentToolError("E_ACTOR", "绑定案件的材料指纹不符", "请使用运行时指定的已登记材料。")
    case_id = f"A{date.today():%Y%m%d}-{fingerprint[:12]}"
    storage = (repo.settings.var_dir / "agent_cases").resolve()
    storage.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Every import parses its own private staging copy. Same-content folders with
    # different filenames must never merge into a shared case directory.
    with TemporaryDirectory(prefix=".import-", dir=storage) as staging:
        staged = Path(staging)
        (staged / "docs").mkdir(mode=0o700)
        for file, digest in zip(files, digests, strict=True):
            shutil.copy2(file, staged / "docs" / file.name)
            if hashlib.sha256((staged / "docs" / file.name).read_bytes()).hexdigest() != digest:
                raise AgentToolError("E_CONFLICT", "复制期间材料发生变化", "请在材料停止修改后重新立案。")
        bundle = load_agent_bundle(staged, case_id=case_id, review_date=review_date)
        destination = storage / f"{case_id}-{uuid.uuid4().hex[:12]}"
        promoted = False
        try:
            with transaction(repo.engine) as session:
                existing = session.exec(select(AgentCaseRow).where(AgentCaseRow.fingerprint == fingerprint)).first()
                if existing:
                    if repo._case(session, existing.case_id).review_date != review_date.isoformat():
                        raise AgentToolError(
                            "E_CONFLICT", "相同材料已按不同基准日立案", "请使用原案件基准日，勿覆盖已登记事实。"
                        )
                    return existing.case_id
                staged.rename(destination)
                promoted = True
                facts = bundle.facts
                facts.entrusted_payment_threshold = repo.settings.entrusted_payment_threshold
                facts.invoice_registry = repo._invoice_registry(session, case_id)
                session.add(
                    CaseRow(
                        case_id=case_id,
                        status="extracted",
                        review_date=review_date.isoformat(),
                        created_at=now(),
                        orchestration="swarm",
                        facts_json=facts.model_dump_json(),
                        source_dir=str(destination),
                    )
                )
                for doc in bundle.documents:
                    session.add(
                        DocumentRow(
                            doc_id=doc.doc_id,
                            case_id=case_id,
                            payload=doc.model_dump_json(),
                            path=str(destination / "docs" / doc.file_name),
                            blocks_json=json.dumps(
                                [b.model_dump(mode="json") for b in bundle.blocks.get(doc.doc_id, [])]
                            ),
                        )
                    )
                session.add(AgentCaseRow(case_id=case_id, fingerprint=fingerprint))
                repo._event(session, case_id, "材料已登记，等待单据录入员分类与提交字段")
        except BaseException:
            if promoted:
                shutil.rmtree(destination)
            raise

    return case_id


def begin_agent_run(repo: Repository, case_id: str) -> RunRow:
    from loanreview.store.skill_store import freeze

    initialize(repo)
    with transaction(repo.engine) as session:
        row = repo._case(session, case_id)
        agent_case = session.get(AgentCaseRow, case_id)
        if agent_case is None:
            raise ValueError("不是可启动的智能体案件")
        if agent_case.run_id:
            old = session.get(RunRow, agent_case.run_id)
            if old and old.status == "running" and row.status in {"extracted", "reviewing"}:
                session.expunge(old)
                return old
        if row.status not in {"extracted", "failed", "drafted"}:
            raise ValueError("不是可启动的智能体案件")
        for grant in session.exec(select(AgentGrantRow).where(AgentGrantRow.case_id == case_id)).all():
            grant.revoked = True
            session.add(grant)
        facts = CaseFacts.model_validate_json(row.facts_json)
        facts.invoice_registry = repo._invoice_registry(session, case_id)
        row.facts_json = facts.model_dump_json()
        row.report_json = None
        session.add(row)
        run = RunRow(
            run_id=uuid.uuid4().hex,
            case_id=case_id,
            requested_mode="agents",
            mode="agents",
            status="running",
            started_at=now(),
            facts_hash=hashlib.sha256(row.facts_json.encode()).hexdigest(),
            policy_snapshot=json.dumps([p.model_dump(mode="json") for p in repo.policies(active_only=True)]),
        )
        agent_case.run_id = run.run_id
        session.add(run)
        session.add(agent_case)
        freeze(session, run)
        session.flush()
        session.expunge(run)
        return run


def issue_agent_tokens(repo: Repository, run_id: str) -> dict[str, str]:
    initialize(repo)
    with transaction(repo.engine) as session:
        run = session.get(RunRow, run_id)
        if run is None or run.mode != "agents" or run.status != "running":
            raise ValueError("不是有效的智能体运行")
        if session.exec(select(AgentGrantRow).where(AgentGrantRow.run_id == run_id)).first():
            raise ValueError("运行已发放凭据")
        tokens = {role: secrets.token_urlsafe(48) for role in sorted(AGENT_ROLES)}
        for role, token in tokens.items():
            session.add(
                AgentGrantRow(
                    token_hash=hashlib.sha256(token.encode()).hexdigest(),
                    run_id=run_id,
                    case_id=run.case_id,
                    actor=role,
                    expires_at=time.time() + 3600,
                )
            )
        return tokens



def issue_agent_stage_token(repo: Repository, run_id: str, role: str) -> str:
    """Single-context host only: one fresh role lease under the tool process gate."""
    from loanreview.mcp_server.agent_service import _lock

    if role not in AGENT_ROLES:
        raise ValueError("阶段角色不在角色卡范围")
    initialize(repo)
    with Session(repo.engine) as session:
        run = session.get(RunRow, run_id)
        if run is None:
            raise ValueError("阶段运行不存在")
        case_id = run.case_id
    with _lock(repo, case_id), transaction(repo.engine) as session:
        run = session.get(RunRow, run_id)
        binding = session.get(AgentCaseRow, case_id)
        case = session.get(CaseRow, case_id)
        live = session.exec(select(AgentGrantRow).where(AgentGrantRow.run_id == run_id,
            AgentGrantRow.revoked == False, AgentGrantRow.expires_at > time.time())).first()  # noqa: E712
        # report_draft completes the durable review before host-side human
        # continuation. It may rotate an existing live lease, never resurrect
        # a cleaned-up completed run whose grants have all been revoked.
        if (run is None or (run.status != "running" and not (run.status == "completed" and live is not None))
                or run.mode != "agents"
                or binding is None or binding.run_id != run_id or case is None or case.status == "decided"):
            raise ValueError("阶段运行已失效")
        for grant in session.exec(select(AgentGrantRow).where(AgentGrantRow.run_id == run_id)).all():
            grant.revoked = True
            session.add(grant)
        for confirmation in session.exec(select(ToolConfirmationRow).where(ToolConfirmationRow.run_id == run_id)).all():
            confirmation.consumed = True
            session.add(confirmation)
        token = secrets.token_urlsafe(48)
        session.add(AgentGrantRow(token_hash=hashlib.sha256(token.encode()).hexdigest(), run_id=run_id,
                                 case_id=case_id, actor=role, expires_at=time.time() + 3600))
        return token

def resolve_agent_token(repo: Repository, token: str) -> AgentPrincipal | None:
    with Session(repo.engine) as session:
        row = session.get(AgentGrantRow, hashlib.sha256(token.encode()).hexdigest())
        if row is None or row.revoked or row.expires_at <= time.time():
            return None
        run = session.get(RunRow, row.run_id)
        case = session.get(CaseRow, row.case_id)
        if run is None or run.mode != "agents" or run.status not in {"running", "completed"} or case is None:
            return None
        if case.status == "decided":
            return None
        return AgentPrincipal(row.actor, row.case_id, row.run_id)


def revoke_agent_tokens(repo: Repository, run_id: str | None = None) -> None:
    initialize(repo)
    with transaction(repo.engine) as session:
        for row in session.exec(select(AgentGrantRow)).all():
            if run_id is None or row.run_id == run_id:
                row.revoked = True
                session.add(row)
        for confirmation in session.exec(select(ToolConfirmationRow)).all():
            if run_id is None or confirmation.run_id == run_id:
                confirmation.consumed = True
                session.add(confirmation)


def finish_agent_run(
    repo: Repository,
    run_id: str,
    *,
    error: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> None:
    """Close a host runtime; completed means an auditable draft exists, never an inferred approval."""
    if min(input_tokens, output_tokens) < 0:
        raise ValueError("用量不能为负数")
    with Session(repo.engine) as session:
        run = session.get(RunRow, run_id)
        if run is None or run.mode != "agents":
            raise ValueError("不是智能体运行")
        case_id = run.case_id
    validation_error = None
    if error is None:
        from loanreview.mcp_server.agent_service import AgentReviewService

        try:
            AgentReviewService(repo)._ensure_current(case_id)
            repo.report(case_id)
        except (ValueError, KeyError):
            validation_error = "运行结束但审核覆盖或报告未完成"
            error = validation_error
    with transaction(repo.engine) as session:
        run = session.get(RunRow, run_id)
        if run is None:
            raise ValueError("运行不存在")
        row = repo._case(session, case_id)
        run.status, run.ended_at = ("failed" if error else "completed"), now()
        run.error = error[:500] if error else None
        run.tokens_in += input_tokens
        run.tokens_out += output_tokens
        session.add(run)
        if error and row.status not in {"awaiting_human", "drafted", "decided"}:
            row.status = "failed"
            session.add(row)
        repo._event(session, case_id, "智能体运行已停止" if error else "智能体运行已完成审核草稿", run_id=run_id)
    revoke_agent_tokens(repo, run_id)
    if validation_error:
        raise ValueError(validation_error)
