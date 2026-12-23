"""The 25-tool protocol: grounded submissions, scoped checks, trusted human decisions."""

from __future__ import annotations

import hashlib
import html
import json
import re
import threading
import time
import uuid
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout
from pydantic import ValidationError
from sqlmodel import Field, Session, SQLModel, select

from loanreview.api.contracts import DecisionRequest
from loanreview.docs.errors import DocFieldError
from loanreview.docs.service import DocFieldService
from loanreview.mcp_server.agent_guards import AgentPrincipal, require_actor, role_tools
from loanreview.mcp_server.confirmations import consume_tool_confirmation
from loanreview.mcp_server.envelope import AgentToolError, canonical_args, error, page, success
from loanreview.mcp_server.finding_refs import resolve_finding
from loanreview.mcp_server.guards import Principal
from loanreview.mcp_server.service import ReviewTools
from loanreview.review.agent_engine import run_checks
from loanreview.review.dependencies import NEEDS, fingerprint, stamp_context
from loanreview.rules import registry
from loanreview.schemas import ApprovalCondition, CaseFacts, Document, Evidence, Finding, FindingStatus, Policy
from loanreview.schemas.tool_io import TOOL_INPUTS
from loanreview.store.agent_models import AgentAuditRow, AgentCaseRow, AgentCheckStampRow, ExtractionTodoRow
from loanreview.store.agent_store import initialize, open_agent_case, revoke_agent_tokens
from loanreview.store.db import transaction
from loanreview.store.finding_repo import current_findings
from loanreview.store.models import DecisionRow, HumanQueueRow, RunRow
from loanreview.store.repository import Conflict, Repository, now


class ConditionReceiptRow(SQLModel, table=True):
    __tablename__ = "agent_condition_receipts"
    case_id: str = Field(primary_key=True)
    source_hash: str


_LOCKS: dict[tuple[str, str], threading.RLock] = {}
_PROCESS_LOCKS: dict[tuple[str, str], FileLock] = {}
_LOCKS_GUARD = threading.Lock()


@contextmanager
def _lock(repo: Repository, case_id: str) -> Iterator[None]:
    database = repo.engine.url.database
    location = str(Path(database).resolve()) if database and database != ":memory:" else str(id(repo.engine))
    key = (location, case_id)
    with _LOCKS_GUARD:
        thread_lock = _LOCKS.setdefault(key, threading.RLock())
        process_lock = _PROCESS_LOCKS.get(key)
        if database and database != ":memory:" and process_lock is None:
            directory = Path(location).parent / ".loanreview-tool-locks"
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            name = hashlib.sha256(canonical_args({"database": location, "case_id": case_id}).encode()).hexdigest()
            process_lock = FileLock(
                directory / f"{name}.lock", timeout=120, mode=0o600,
                fallback_to_soft=False, preserve_lock_file=True,
            )
            _PROCESS_LOCKS[key] = process_lock
    with thread_lock:
        if process_lock is None:
            yield
            return
        try:
            # Web host and MCP child share a database but not Python locks.
            # Keep confirmation consumption and the ensuing write in one gate.
            with process_lock:
                yield
        except Timeout as exc:
            raise AgentToolError("E_STATE", "当前案件工具仍在执行", "等待本次调用结束后重新读取状态。") from exc


def _short(finding: Finding) -> str:
    # Eight hex characters reduce collisions; resolution still checks uniqueness.
    return "F" + finding.finding_id[:8]


def _compact(finding: Finding) -> str:
    refs = list(dict.fromkeys(e.ref or f"{e.doc_id}:p{e.page}" for e in finding.evidence))
    return (
        f"{_short(finding)} {finding.check_id} {finding.status.value} {finding.severity.value} "
        f"{finding.title[:80]} | {finding.message[:180]} | owner {registry.all_specs()[finding.check_id].owner_role}"
        f" | 证据 {', '.join(refs[:8])} | 说明 {len(finding.annotations)} 条"
    )


class AgentReviewService:
    def __init__(self, repo: Repository):
        self.repo = repo
        initialize(repo)
        self.docs = DocFieldService(repo)

    def dispatch(
        self,
        tool: str,
        args: dict[str, Any],
        *,
        principal: AgentPrincipal,
        confirmation_nonce: str | None = None,
        raw_args: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        started = time.monotonic()
        digest = "invalid-json"
        try:
            digest = hashlib.sha256(canonical_args(raw_args if raw_args is not None else args).encode()).hexdigest()
            if tool not in TOOL_INPUTS:
                raise AgentToolError("E_INVALID", "未知工具", "先查看tools/list。")
            values = TOOL_INPUTS[tool].model_validate(args).model_dump(mode="json")
            principal.require(values.get("case_id", principal.case_id), values.get("actor"))
            if tool not in role_tools(principal.actor):
                raise AgentToolError("E_ACTOR", "角色卡未授权此工具", "交由负责此操作的成员处理。")
            require_actor(
                tool,
                principal.actor,
                values.get("check_ids") or ([values["check_id"]] if tool == "semantic_judge" else None),
            )
            with _lock(self.repo, principal.case_id):
                self._run(principal)
                data = self._execute(
                    tool, values, principal, confirmation_nonce, raw_args if raw_args is not None else args
                )
            result = success(data)
        except (AgentToolError, DocFieldError) as exc:
            result = error(exc.code, str(exc), exc.hint, getattr(exc, "details", None))
        except ValidationError as exc:
            result = error(
                "E_INVALID",
                "工具参数校验失败",
                "请按输入schema修正参数。",
                [{"loc": list(e["loc"]), "type": e["type"]} for e in exc.errors()[:20]],
            )
        except PermissionError as exc:
            result = error("E_ACTOR", str(exc), "请使用本次运行的正确角色。")
        except Conflict as exc:
            result = error("E_CONFLICT", str(exc), "重新读取案件/结论后重试；不要复用旧裁决。")
        except KeyError as exc:
            result = error("E_NOT_FOUND", str(exc), "重新读取案件和有效编号。")
        except (ValueError, OSError) as exc:
            result = error("E_INVALID", str(exc), "核对输入和原文引用后重试。")
        except Exception:
            # Traceback stays out of model context; no credentials or raw document text in audit.
            result = error("E_INTERNAL", "工具内部错误", "保留本次审计记录，由本地维护人员检查服务日志。")
        with transaction(self.repo.engine) as session:
            session.add(
                AgentAuditRow(
                    case_id=principal.case_id,
                    run_id=principal.run_id,
                    actor=principal.actor,
                    tool=tool,
                    args_sha=digest,
                    ok=result["ok"],
                    code=result.get("error", {}).get("code"),
                    ms=round((time.monotonic() - started) * 1000, 2),
                    at=now(),
                )
            )
        return result

    def _run(self, principal: AgentPrincipal) -> RunRow:
        with Session(self.repo.engine) as session:
            run = session.get(RunRow, principal.run_id)
            binding = session.get(AgentCaseRow, principal.case_id)
            if (
                run is None
                or run.case_id != principal.case_id
                or run.mode != "agents"
                or run.status not in {"running", "completed"}
                or binding is None
                or binding.run_id != run.run_id
            ):
                raise AgentToolError("E_STATE", "运行已结束或身份不属于当前运行", "启动新的案件运行。")
            session.expunge(run)
            return run

    def _legacy(self, principal: AgentPrincipal) -> ReviewTools:
        return ReviewTools(self.repo, Principal(principal.actor, principal.case_id, principal.run_id))

    def _writable(self, case_id: str) -> None:
        with Session(self.repo.engine) as session:
            if self.repo._case(session, case_id).status == "decided":
                raise AgentToolError("E_STATE", "案件已定稿", "已定稿结果不能修改。")

    def _sync(self, case_id: str) -> CaseFacts:
        for doc in self.docs.documents(case_id):
            self.docs._document(case_id, doc)
        facts, _ = self.docs.build_facts(case_id)
        with transaction(self.repo.engine) as session:
            row = self.repo._case(session, case_id)
            if row.facts_json != facts.model_dump_json():
                if row.status == "decided":
                    raise AgentToolError("E_STATE", "已定稿事实发生变化", "请人工调查源数据，不得覆盖定稿。")
                row.facts_json = facts.model_dump_json()
                row.report_json = None
                if row.status in {"drafted", "awaiting_human"}:
                    row.status = "reviewing"
                session.add(row)
        return facts

    def _candidates(self, case_id: str) -> list[dict[str, Any]]:
        paragraphs = []
        heading = re.compile(
            r"^(?:[一二三四五六七八九十0-9]+[、.]\s*)?"
            r"(?:放款前提条件|放款条件|提款条件|用款条件|前提条件|其他要求)[：:]?\s*(.*)$"
        )
        # Recognisable scalar/sign-off fields terminate a condition section.
        boundary = re.compile(r"^(?:批复日期|审批日期|批准日期|签发日期|落款日期|联系人)[：:]")
        synthetic_footer = re.compile(
            r"^示例银行\s*/\s*(?:全部|所有)主体(?:与|和)号码均为虚构(?:\s*/\s*数字\s*PDF\s*测试样本)?"
            r"(?:\s*\|\s*\d+\s*/\s*\d+)?$"
        )
        for short, row in self.docs.documents(case_id).items():
            doc = Document.model_validate_json(row.payload)
            if doc.doc_type.value != "credit_approval":
                continue
            in_section = False
            for number in doc.source_pages or range(1, doc.pages + 1):
                lines = self.docs.lines(case_id, short, number)
                for index, line in enumerate(lines):
                    text = line.text.strip()
                    if not text or re.match(r"^第\s*[0-9]+\s*页|^模拟数据.*仅供测试", text):
                        continue
                    if synthetic_footer.fullmatch(text):
                        continue
                    # A scan can split the synthetic footer at its vertical divider.
                    # Only drop the physical page count immediately after that footer.
                    if (index and index == len(lines) - 1
                            and synthetic_footer.fullmatch(lines[index - 1].text.strip())
                            and re.fullmatch(rf"\|?\s*{number}\s*/\s*{doc.pages}", text)):
                        continue
                    if boundary.match(text):
                        in_section = False
                        continue
                    title = heading.match(text)
                    if title:
                        in_section = True
                        text = title[1].strip()
                        if not text:
                            continue
                    keyword = re.search(r"放款前|前提条件|提款前|用款条件|其他要求|放款条件|须|需|应当|方可", text)
                    obligation = re.search(
                        r"(?:提供|提交|取得|办理|落实|完成).{0,60}(?:决议|材料|证明|登记|质押|抵押|后)", text
                    )
                    if in_section or keyword or obligation:
                        paragraphs.append({"refs": [line.ref], "text": text})
        return paragraphs

    def _condition_hash(self, case_id: str) -> str:
        return hashlib.sha256(canonical_args({"paragraphs": self._candidates(case_id)}).encode()).hexdigest()

    def _ready(self, case_id: str, checks: list[str]) -> CaseFacts:
        missing = self.docs.missing_required(case_id)
        if missing:
            raise AgentToolError(
                "E_DEPENDENCY",
                "单据尚未完成分类/必填字段提交",
                "通知doc_clerk补录；原文确无此字段须显式提交null和原因。",
                missing,
            )
        facts = self._sync(case_id)
        if any(c in {"C-APR-002", "C-DOC-002"} for c in checks) and facts.approval:
            with Session(self.repo.engine) as session:
                receipt = session.get(ConditionReceiptRow, case_id)
                if receipt is None or receipt.source_hash != self._condition_hash(case_id):
                    raise AgentToolError(
                        "E_DEPENDENCY",
                        "批复条件尚未核对提交",
                        "请condition_analyst读取conditions_candidates并提交完整清单（无条件时提交空清单）。",
                    )
        return facts

    def _stale(self, case_id: str, facts: CaseFacts) -> list[str]:
        findings = self.repo.findings(case_id)
        with Session(self.repo.engine) as session:
            stamps = {
                s.check_id: s.facts_hash
                for s in session.exec(select(AgentCheckStampRow).where(AgentCheckStampRow.case_id == case_id)).all()
            }
            binding = session.get(AgentCaseRow, case_id)
            run = session.get(RunRow, binding.run_id) if binding and binding.run_id else None
            if run is None:
                return list(registry.all_specs())
            context = stamp_context(self.repo, run)
        coverage = {f.check_id for f in findings}
        return [
            cid
            for cid in registry.all_specs()
            if cid not in coverage or stamps.get(cid) != fingerprint(facts, cid, findings, **context)
        ]

    def _finding(self, case_id: str, identifier: str) -> Finding:
        return resolve_finding(self.repo.findings(case_id), identifier)

    def _execute(self, tool: str, a: dict[str, Any], p: AgentPrincipal, nonce: str | None, raw: dict) -> Any:
        cid, actor = p.case_id, p.actor
        legacy = self._legacy(p)
        if tool == "case_open":
            bound = open_agent_case(self.repo, a["path"], a["review_date"], expected_case_id=cid)
            return {"case_id": bound, "run_id": p.run_id, "next": "case_overview"}
        if tool == "case_overview":
            facts = self._sync(cid)
            missing = self.docs.missing_required(cid)
            with Session(self.repo.engine) as session:
                case = self.repo._case(session, cid)
                todos = session.exec(
                    select(ExtractionTodoRow).where(
                        ExtractionTodoRow.case_id == cid, ExtractionTodoRow.resolved.is_(False)
                    )
                ).all()
                pending = len(self.repo._pending(session, cid))
                state = case.status
            documents = [
                {
                    "doc": short,
                    "name": Document.model_validate_json(row.payload).file_name,
                    "type": Document.model_validate_json(row.payload).doc_type.value,
                    "pages": Document.model_validate_json(row.payload).pages,
                    "source_pages": Document.model_validate_json(row.payload).source_pages,
                    "source_doc_id": Document.model_validate_json(row.payload).source_doc_id,
                    "unsubmitted_required": missing.get(short, []),
                }
                for short, row in self.docs.documents(cid).items()
            ]
            result = page(documents, a["offset"], a["limit"], key="documents")
            visible_missing = {item["doc"]: item.pop("unsubmitted_required") for item in result["documents"]}
            result.update(
                case_id=cid,
                phase="extracting" if missing else state,
                unsubmitted_required={doc: keys for doc, keys in visible_missing.items() if keys},
                unsubmitted_document_count=len(missing),
                findings=dict(Counter(f.status.value for f in self.repo.findings(cid))),
                pending_human=pending,
                stale_checks=self._stale(cid, facts),
                todos=[{"id": t.id, "finding_id": t.finding_id, "note": t.note[:120]} for t in todos[:3]],
                todos_total=len(todos),
                todos_hint="通过finding_detail读取完整复核说明",
            )
            return result
        if tool == "doc_read":
            return self.docs.read_pages(cid, a["doc"], a["pages"])
        if tool == "doc_search":
            return self.docs.search(cid, a["query"], a["docs"], a["limit"])
        if tool == "doc_classify":
            self._writable(cid)
            return self.docs.classify(
                cid, a["doc"], a["doc_type"], a["version"], a["evidence"], actor, pages=a["pages"]
            )
        if tool == "seal_inspect":
            self._writable(cid)
            return self.docs.inspect_seals(cid, a["doc"], actor)
        if tool == "field_spec":
            return self.docs.field_spec(a["doc_type"])
        if tool == "fields_submit":
            self._writable(cid)
            data = self.docs.submit(cid, a["doc"], a["fields"], actor)
            self._sync(cid)
            return data
        if tool == "fields_get":
            return self.docs.get_fields(cid, a["doc"], a["keys"], a["offset"])
        if tool == "conditions_candidates":
            return {"paragraphs": self._candidates(cid), "hint": "请同时通读批复原文；候选检索不证明不存在其他条件。"}
        if tool == "conditions_submit":
            return self._submit_conditions(cid, a["conditions"])
        if tool == "checks_list":
            return page(
                [
                    {
                        "id": s.check_id,
                        "name": s.name,
                        "kind": s.kind.value,
                        "severity": s.severity.value,
                        "owner": s.owner_role,
                        "needs": list(NEEDS[s.check_id]),
                    }
                    for s in registry.all_specs().values()
                    if a["owner"] is None or s.owner_role == a["owner"]
                ],
                a["offset"],
                a["limit"],
                key="checks",
            )
        if tool in {"checks_run", "semantic_judge"}:
            checks = a["check_ids"] if tool == "checks_run" else [a["check_id"]]
            facts = self._ready(cid, checks)
            self._writable(cid)
            policies = [Policy.model_validate(x) for x in json.loads(self._run(p).policy_snapshot)]
            findings = run_checks(self.repo, p, facts, checks, policies, semantic=tool == "semantic_judge")
            result = page([_compact(f) for f in findings], key="results")
            with Session(self.repo.engine) as session:
                stamps = {check: session.get(AgentCheckStampRow, (cid, check)).facts_hash for check in checks}
            result["facts_hash"] = hashlib.sha256(canonical_args(stamps).encode()).hexdigest()
            result["check_stamps"] = stamps
            return result
        if tool == "findings_list":
            return page(
                [
                    _compact(f)
                    for f in self.repo.findings(cid)
                    if (not a["open_only"] or f.status.value in {"fail", "warn", "needs_human"})
                    and (not a["owner"] or registry.all_specs()[f.check_id].owner_role == a["owner"])
                    and (not a["group"] or registry.all_specs()[f.check_id].group.startswith(a["group"]))
                ],
                a["offset"],
                a["limit"],
            )
        if tool == "finding_detail":
            return self._detail(cid, self._finding(cid, a["finding_id"]))
        if tool in {"finding_annotate", "finding_escalate"}:
            self._writable(cid)
            finding = self._finding(cid, a["finding_id"])
            updated = (
                legacy.annotate(finding.finding_id, actor, a["note"])
                if tool == "finding_annotate"
                else legacy.escalate(finding.finding_id, actor, a["question"])
            )
            if a.get("suspect_extraction"):
                with transaction(self.repo.engine) as session:
                    session.add(
                        ExtractionTodoRow(
                            id=uuid.uuid4().hex,
                            case_id=cid,
                            finding_id=updated.finding_id,
                            requested_by=actor,
                            note=a["note"],
                        )
                    )
            return {"finding_id": updated.finding_id, "result": _compact(updated)}
        if tool == "decision_record":
            finding = self._finding(cid, a["finding_id"])
            facts = self._ready(cid, [finding.check_id])
            if finding.check_id in self._stale(cid, facts):
                raise AgentToolError(
                    "E_DEPENDENCY",
                    "待裁决结论引用了旧事实或旧绑定",
                    "先由所属成员重跑该检查并刷新草稿，再请审核员确认当前结论。",
                )
            with Session(self.repo.engine) as session:
                if self.repo._case(session, cid).status not in {"drafted", "awaiting_human"}:
                    raise AgentToolError("E_STATE", "当前材料更正或检查尚未完成", "先完成检查并调用report_draft。")
                pending = self.repo._pending(session, cid)
                if not any((q.check_id, q.subject_key) == (finding.check_id, finding.subject_key) for q in pending):
                    raise AgentToolError(
                        "E_STATE", "事项尚未提交人工队列", "先finding_escalate写明问题，再起草报告和请求人工确认。"
                    )
            confirmation = consume_tool_confirmation(self.repo, nonce, p, tool, raw)
            response = self.repo.decide(
                finding.finding_id,
                DecisionRequest(
                    reviewer=confirmation.reviewer,
                    action=a["action"],
                    comment=a["comment"],
                    promote_to_policy=a["promote_to_policy"],
                ),
            )
            return {
                "decision_id": response.decision.decision_id,
                "finding_id": response.finding.finding_id,
                "result": _compact(response.finding),
                "policy_id": response.policy.policy_id if response.policy else None,
            }
        if tool == "policy_search":
            policies = [Policy.model_validate(x) for x in json.loads(self._run(p).policy_snapshot)]
            return page(
                [policy.model_dump(mode="json") for policy in policies if policy.check_id == a["check_id"]],
                a["offset"],
                a["limit"],
                key="policies",
            )
        if tool == "policy_propose":
            from loanreview.mcp_server.policy_preview import preview_policy
            from loanreview.schemas import HumanDecision

            with Session(self.repo.engine) as session:
                source = session.get(DecisionRow, a["decision_id"])
                if source is None:
                    raise KeyError("人工裁决不存在")
                if source.case_id != cid:
                    raise AgentToolError("E_ACTOR", "口径来源裁决不属于本案", "只能引用当前绑定案件的人工裁决。")
                if not HumanDecision.model_validate_json(source.payload).promote_to_policy:
                    raise AgentToolError("E_STATE", "该人工裁决未授权沉淀为口径", "不能把单笔改判自行扩展为后续口径。")
            result = legacy.policy_propose(a["decision_id"], actor)
            result["preview"] = preview_policy(self.repo, Policy.model_validate(result), current_case_id=cid)
            # Preserve the full draft conditions. Drop only sample details if the
            # bounded MCP envelope would otherwise become too large.
            if len(canonical_args({"ok": True, "data": result})) > 5800:
                result["preview"].pop("current_case_changes", None)
            return result
        if tool == "policy_activate":
            policies = [policy for policy in self.repo.policies() if policy.policy_id == a["policy_id"]]
            if not policies:
                raise KeyError("口径不存在")
            policy = policies[0]
            with Session(self.repo.engine) as session:
                sources = [session.get(DecisionRow, identifier) for identifier in policy.source_decision_ids]
                if not sources or any(source is None or source.case_id != cid for source in sources):
                    raise AgentToolError("E_ACTOR", "口径来源不属于本案", "只能审批本案裁决生成的口径。")
                from loanreview.schemas import HumanDecision

                if any(not HumanDecision.model_validate_json(source.payload).promote_to_policy for source in sources):
                    raise AgentToolError("E_STATE", "来源人工裁决未授权沉淀口径", "不能激活未经沉淀许可的旧草案。")
            confirmation = consume_tool_confirmation(self.repo, nonce, p, tool, raw)
            activated = self.repo.set_policy_status(policy.policy_id, "ACTIVE", confirmation.reviewer, policy.version)
            return {
                "policy_id": activated.policy_id,
                "version": activated.version,
                "status": activated.status,
                "effective": "后续新运行；本次冻结口径不变",
            }
        if tool == "report_draft":
            return self._draft(p, a["summary"])
        if tool == "report_render":
            return self._render(cid)
        if tool == "report_finalize":
            self._ensure_current(cid)
            consume_tool_confirmation(self.repo, nonce, p, tool, raw)
            self.repo.adjudication_complete(cid)
            self.repo.finalize(cid)
            revoke_agent_tokens(self.repo, p.run_id)
            return {"case_id": cid, "status": "decided", **self._render(cid)}
        raise ValueError("未实现的工具")

    def _submit_conditions(self, case_id: str, submitted: list[dict]) -> dict:
        self._writable(case_id)
        facts = self._sync(case_id)
        baseline = facts.model_dump_json()
        candidates = self._candidates(case_id)
        if any(not any(c["text"] in item["text"] for item in submitted) for c in candidates):
            raise AgentToolError("E_INVALID", "遗漏批复候选条件", "逐条保留原文条件，不得删去未落实要求。")
        conditions = []
        old_by_text = {c.text: c for c in facts.approval_conditions}
        for item in submitted:
            refs = item["refs"]
            doc = refs[0].split(":", 1)[0]
            row, document = self.docs._document(case_id, doc)
            if document.doc_type.value != "credit_approval":
                raise AgentToolError("E_INVALID", "条件必须引用授信批复", "重新读取批复段落。")
            lines = self.docs.cited_lines(case_id, doc, refs)
            source = "\n".join(line.text for line in lines)
            if item["text"] not in source or len(source) > 2000:
                raise AgentToolError(
                    "E_UNGROUNDED", "条件原文不能从引用行核实", "逐条提交原文，不得改写或合并不相邻条款。"
                )
            normalized = re.sub(r"[\s。；;]", "", item["text"])
            required = (
                ["board_resolution"]
                if re.fullmatch(r"(?:放款前)?(?:须|需|应)?提供(?:股东会|董事会)决议", normalized)
                else []
            )
            category, bound = ("documents", "C-DOC-002") if required else ("pre_disbursement", None)
            if (
                item["category"] != category
                or item["required_doc_types"] != required
                or item["bound_check_id"] != bound
            ):
                raise AgentToolError(
                    "E_INVALID",
                    "条件绑定尚未被服务端验证",
                    f"允许category={category}, required_doc_types={required}, "
                    f"bound_check_id={bound}；其他语义交人工核验。",
                )
            line = lines[0]
            evidence = Evidence(doc_id=row.doc_id, page=line.page, bbox=line.bbox, text=source, ref=line.ref)
            old = old_by_text.get(item["text"])
            condition = ApprovalCondition(
                cond_id=old.cond_id if old else f"{case_id}:cond:{uuid.uuid4().hex}",
                text=item["text"],
                category=category,
                required_doc_types=required,
                bound_check_id=bound,
                evidence=evidence,
                parse_confidence=min(
                    item["confidence"], min(line.confidence for line in lines), 1 if required else 0.5
                ),
            )
            conditions.append(condition)
        if len({c.text for c in conditions}) != len(conditions):
            raise ValueError("重复条件")
        if len({c.cond_id for c in conditions}) != len(conditions):
            raise AgentToolError("E_CONFLICT", "条件编号重复", "核查原条件记录后重新提交。")
        if any(old.text not in {c.text for c in conditions} for old in facts.approval_conditions):
            raise ValueError("不得删除已经提交的原文条件")
        facts.approval_conditions = conditions
        with transaction(self.repo.engine) as session:
            row = self.repo._case(session, case_id)
            if row.status == "decided":
                raise AgentToolError("E_STATE", "案件已定稿", "已定稿结果不能修改。")
            if row.facts_json != baseline:
                raise Conflict("条件核验期间案件事实已更正，请重新读取后提交")
            row.facts_json = facts.model_dump_json()
            row.report_json = None
            if row.status in {"drafted", "awaiting_human"}:
                row.status = "reviewing"
            session.add(row)
            receipt = session.get(ConditionReceiptRow, case_id) or ConditionReceiptRow(case_id=case_id, source_hash="")
            receipt.source_hash = self._condition_hash(case_id)
            session.add(receipt)
        return {"saved": len(conditions), "cond_ids": [c.cond_id for c in conditions]}

    def _detail(self, case_id: str, finding: Finding) -> dict:
        result = finding.model_dump(mode="json")
        mapping = {row.doc_id: short for short, row in self.docs.documents(case_id).items()}
        contexts = []
        for evidence in finding.evidence:
            short = mapping.get(evidence.doc_id)
            if short and evidence.ref:
                lines = self.docs.lines(case_id, short, evidence.page)
                anchor = next((line.number for line in lines if line.ref == evidence.ref), None)
                if anchor:
                    contexts.append(
                        {
                            "ref": evidence.ref,
                            "lines": [f"{line.ref} {line.text}" for line in lines if abs(line.number - anchor) <= 2],
                        }
                    )
        result["contexts"] = contexts
        with Session(self.repo.engine) as session:
            result["decisions"] = [
                d.model_dump(mode="json")
                for d in self.repo._decisions(session, case_id)
                if d.finding_id in {finding.finding_id, finding.supersedes}
            ]
        if len(canonical_args(result)) > 5600:
            # Complete finding remains on disk; page-sized source is accessed through doc_read.
            result.pop("contexts", None)
            result["context_hint"] = "上下文超限，请使用证据ref通过doc_read读取；原始结论完整保留。"
        return result

    def _ensure_current(self, case_id: str) -> CaseFacts:
        facts = self._ready(case_id, list(registry.all_specs()))
        stale = self._stale(case_id, facts)
        # Human annotations change finding IDs but do not invalidate their own source facts.
        if stale:
            raise AgentToolError(
                "E_DEPENDENCY",
                "检查覆盖不完整或引用旧事实/旧绑定结论",
                "请对应owner重跑列出的检查，最后重跑C-APR-002。",
                {"checks": stale},
            )
        return facts

    def _draft(self, principal: AgentPrincipal, summary: str) -> dict:
        cid = principal.case_id
        self._writable(cid)
        self._ensure_current(cid)
        with transaction(self.repo.engine) as session:
            row = self.repo._case(session, cid)
            # Another MCP/HTTP connection may finalize after the preflight check.
            # BEGIN IMMEDIATE makes this recheck and the report write one boundary.
            if row.status == "decided":
                raise AgentToolError("E_STATE", "案件已定稿", "已定稿结果不能修改。")
            findings = current_findings(session, cid)
            pending = self.repo._pending(session, cid)
            # NEEDS_HUMAN findings become an explicit queue before any human tool may resolve them.
            keys = {(q.check_id, q.subject_key) for q in pending}
            for finding in findings:
                if finding.status == FindingStatus.NEEDS_HUMAN and (finding.check_id, finding.subject_key) not in keys:
                    session.add(
                        HumanQueueRow(
                            id=uuid.uuid4().hex,
                            case_id=cid,
                            check_id=finding.check_id,
                            subject_key=finding.subject_key,
                            reason="请核验原文并裁决：" + finding.title,
                        )
                    )
            session.flush()
            row.status = "awaiting_human" if self.repo._pending(session, cid) else "drafted"
            report = self.repo._report(session, row, summary)
            run = session.get(RunRow, principal.run_id)
            if run:
                run.status, run.ended_at = "completed", now()
                session.add(run)
        return {
            "case_id": cid,
            "verdict": report.verdict.value,
            "summary": report.summary,
            "findings": len(report.findings),
            "next": "report_render",
        }

    def _render(self, case_id: str) -> dict:
        self._ensure_current(case_id)
        report = self.repo.report(case_id)
        directory = self.repo.settings.var_dir / "reports"
        directory.mkdir(parents=True, exist_ok=True)
        markdown = directory / f"{case_id}.md"
        html_path = directory / f"{case_id}.html"
        markdown.write_text(report.markdown, encoding="utf-8")
        html_path.write_text(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>放款审核意见书</title>'
            "<style>body{max-width:1000px;margin:40px auto;padding:20px;font:16px/1.8 system-ui}"
            "pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>"
            f"<body><pre>{html.escape(report.markdown)}</pre></body></html>",
            encoding="utf-8",
        )
        return {
            "markdown_path": str(markdown.resolve()),
            "html_path": str(html_path.resolve()),
            "verdict": report.verdict.value,
        }
