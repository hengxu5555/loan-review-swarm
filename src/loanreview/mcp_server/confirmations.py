"""One-use approvals issued only by a trusted local runtime after a human interrupt."""

import hashlib
import secrets
import time
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, SQLModel, select

from loanreview.fields.store import FieldValueRow
from loanreview.mcp_server.agent_guards import ASK_TOOLS, AgentPrincipal
from loanreview.mcp_server.envelope import AgentToolError, canonical_args
from loanreview.mcp_server.finding_refs import resolve_finding
from loanreview.store.agent_models import ToolConfirmationRow
from loanreview.store.db import transaction
from loanreview.store.finding_repo import current_findings
from loanreview.store.models import CaseRow, DocumentRow, PolicyRow, RunRow
from loanreview.store.repository import Repository


@dataclass(frozen=True)
class Confirmation:
    reviewer: str
    interaction_id: str


def ask_snapshot(session: Session, principal: AgentPrincipal, tool: str, args: dict[str, Any]) -> str:
    case = session.get(CaseRow, principal.case_id)
    if case is None:
        raise ValueError("确认对应案件不存在")
    principal.require(args.get("case_id", principal.case_id), args.get("actor"))
    if tool == "policy_activate":
        rows = session.exec(select(PolicyRow).where(PolicyRow.policy_id == args.get("policy_id"))).all()
        if not rows:
            raise ValueError("确认对应口径不存在")
        policy = max(rows, key=lambda value: value.version)
        content: Any = {"policy_id": policy.policy_id, "version": policy.version, "payload": policy.payload}
    elif tool == "decision_record":
        finding = resolve_finding(current_findings(session, principal.case_id), str(args.get("finding_id", "")))
        content = {"finding": finding.model_dump(mode="json"), "facts": case.facts_json}
    elif tool == "report_finalize":
        content = {
            "report": case.report_json,
            "facts": case.facts_json,
            "status": case.status,
            "findings": [item.model_dump(mode="json") for item in current_findings(session, principal.case_id)],
        }
    else:
        raise ValueError("不支持的人工确认工具")
    # The agent path writes FieldValueRow, while legacy extraction still uses
    # fields_json. Bind both plus the current Document payload (classification)
    # for every ASK tool, including policy approval based on this case.
    docs = session.exec(select(DocumentRow).where(DocumentRow.case_id == principal.case_id)).all()
    fields = session.exec(select(FieldValueRow).where(FieldValueRow.case_id == principal.case_id)).all()
    snapshot = {
        "resource": content,
        "facts": case.facts_json,
        "documents": sorted((doc.doc_id, doc.payload, doc.fields_json) for doc in docs),
        "agent_fields": sorted((field.doc_id, field.key, field.payload) for field in fields),
    }
    return hashlib.sha256(canonical_args(snapshot).encode()).hexdigest()


def snapshot_tool_confirmation(repo: Repository, principal: AgentPrincipal, tool: str, args: dict[str, Any]) -> str:
    with Session(repo.engine) as session:
        return ask_snapshot(session, principal, tool, args)


def issue_tool_confirmation(
    repo: Repository,
    principal: AgentPrincipal,
    tool: str,
    args: dict[str, Any],
    interaction_id: str,
    reviewer: str = "审核员",
    expected_resource_sha: str | None = None,
) -> str:
    """Host-only API. Never register this function as an MCP or HTTP endpoint."""
    if (
        tool not in ASK_TOOLS
        or principal.actor != "chief_reviewer"
        or not interaction_id.strip()
        or not reviewer.strip()
    ):
        raise ValueError("人工确认范围无效")
    SQLModel.metadata.create_all(repo.engine)
    token = secrets.token_urlsafe(48)
    with transaction(repo.engine) as session:
        columns = session.connection().exec_driver_sql("PRAGMA table_info(tool_confirmations)").all()
        if "resource_sha" not in {column[1] for column in columns}:
            session.connection().exec_driver_sql(
                "ALTER TABLE tool_confirmations ADD COLUMN resource_sha TEXT DEFAULT ''"
            )
        run = session.get(RunRow, principal.run_id)
        if run is None or run.case_id != principal.case_id or run.status not in {"running", "completed"}:
            raise ValueError("人工确认不属于有效运行")
        scoped_id = f"{principal.run_id}:{interaction_id}"
        if session.exec(select(ToolConfirmationRow).where(ToolConfirmationRow.interaction_id == scoped_id)).first():
            raise ValueError("这次人工确认已经使用，不能再次签发")
        resource_sha = ask_snapshot(session, principal, tool, args)
        if expected_resource_sha is not None and expected_resource_sha != resource_sha:
            raise ValueError("确认期间资源已更新，请重新展示内容并取得人工确认")
        session.add(
            ToolConfirmationRow(
                token_hash=hashlib.sha256(token.encode()).hexdigest(),
                run_id=principal.run_id,
                case_id=principal.case_id,
                actor=principal.actor,
                tool=tool,
                args_sha=hashlib.sha256(canonical_args(args).encode()).hexdigest(),
                resource_sha=resource_sha,
                interaction_id=scoped_id,
                reviewer=reviewer[:80],
                expires_at=time.time() + 120,
            )
        )
    return token


def consume_tool_confirmation(
    repo: Repository,
    nonce: str | None,
    principal: AgentPrincipal,
    tool: str,
    args: dict[str, Any],
) -> Confirmation:
    failure = AgentToolError("E_STATE", "尚未取得本次操作的人工确认", "请通过运行时确认弹窗逐次批准；拒绝后不要重试。")
    if not nonce:
        raise failure
    with transaction(repo.engine) as session:
        row = session.get(ToolConfirmationRow, hashlib.sha256(nonce.encode()).hexdigest())
        expected = (
            principal.run_id,
            principal.case_id,
            principal.actor,
            tool,
            hashlib.sha256(canonical_args(args).encode()).hexdigest(),
        )
        if (
            row is None
            or row.consumed
            or row.expires_at <= time.time()
            or (row.run_id, row.case_id, row.actor, row.tool, row.args_sha) != expected
        ):
            raise failure
        run = session.get(RunRow, principal.run_id)
        if run is None or run.status not in {"running", "completed"}:
            raise failure
        if row.resource_sha != ask_snapshot(session, principal, tool, args):
            raise AgentToolError("E_CONFLICT", "确认后资源已更新，本次授权失效", "重新展示当前内容并取得人工确认。")
        row.consumed = True
        session.add(row)
        return Confirmation(row.reviewer, row.interaction_id.removeprefix(f"{principal.run_id}:"))


def revoke_confirmations(repo: Repository) -> None:
    with Session(repo.engine) as session:
        for row in session.exec(select(ToolConfirmationRow)).all():
            if not row.consumed:
                row.consumed = True
                session.add(row)
        session.commit()
