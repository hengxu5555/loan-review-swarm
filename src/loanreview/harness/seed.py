"""Explicit synthetic stages in a fresh one-case/one-run evaluation database.

Never an MCP tool or normal ingestion path. SYNTHETIC_SEED fields are ideal
inputs, excluded from extraction-quality measurements. Checks remain real.
"""

import json
import re
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from loanreview.docs.segments import create_segment
from loanreview.fields.spec import load_spec
from loanreview.fields.store import ClassificationRow, FieldSubmissionRow, FieldValueRow
from loanreview.mcp_server.agent_service import AgentReviewService, ConditionReceiptRow
from loanreview.schemas import CaseFacts, Document
from loanreview.store.agent_models import AgentCaseRow
from loanreview.store.db import transaction
from loanreview.store.models import CaseRow, DocumentRow, FindingRow, RunRow
from loanreview.store.repository import Repository, now

MARKER = "SYNTHETIC_SEED"


def _value(value: Any) -> Any:
    if isinstance(value, dict):
        return _value(value["value"]) if "value" in value else {key: _value(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_value(child) for child in value]
    return value


def _fresh(session: Session, repo: Repository, case_id: str) -> tuple[CaseRow, str]:
    case = repo._case(session, case_id)
    binding = session.get(AgentCaseRow, case_id)
    runs = session.exec(select(RunRow)).all()
    if (
        len(session.exec(select(CaseRow)).all()) != 1
        or len(runs) != 1
        or binding is None
        or binding.run_id != runs[0].run_id
        or runs[0].case_id != case_id
        or runs[0].mode != "agents"
        or runs[0].status != "running"
        or case.status not in {"extracted", "reviewing"}
        or case.report_json is not None
    ):
        raise ValueError("合成预置仅允许全新单案件、单运行的隔离评测库")
    for model in (FindingRow, FieldValueRow, FieldSubmissionRow, ClassificationRow, ConditionReceiptRow):
        if session.exec(select(model)).first() is not None:
            raise ValueError("已有录入、分类、条件或结论，不得覆盖为合成预置")
    return case, runs[0].run_id


def seed_case(repo: Repository, case_id: str, seed: dict[str, Any]) -> None:
    stage = seed.get("stage")
    if (
        seed.get("synthetic") is not True
        or seed.get("truth_mode") is not True
        or stage not in {"after_docs", "after_conditions", "after_review"}
    ):
        raise ValueError("预置事实必须显式指定 synthetic、truth_mode 和受支持的阶段")
    if repo.settings.ocr_backend == "vlm" or (stage == "after_review" and repo.settings.llm_enabled):
        raise ValueError("合成前置阶段只允许本地保守检查；不得隐式调用模型")
    truth = CaseFacts.model_validate(seed["facts"])
    if truth.case_id != seed.get("source_case_id") or not re.fullmatch(r"(?:dev|evolution)-[0-9]{3}", truth.case_id):
        raise ValueError("预置事实与合成来源编号不一致")
    service = AgentReviewService(repo)
    actual = {
        Document.model_validate_json(row.payload).file_name: row for row in service.docs.documents(case_id).values()
    }
    physical = [doc for doc in truth.documents if doc.source_doc_id is None]
    attachments = [doc for doc in truth.documents if doc.source_doc_id is not None]
    if len(physical) != len(actual) or len({doc.file_name for doc in physical}) != len(physical):
        raise ValueError("合成预置物理材料清单不完整或存在重复映射")
    mapping = {}
    for document in physical:
        row = actual.get(Path(document.file_name).name)
        current = Document.model_validate_json(row.payload) if row else None
        if current is None or document.sha256 != current.sha256 or document.pages != current.pages:
            raise ValueError("合成预置必须与已登记材料名称、哈希、页数一致")
        mapping[document.doc_id] = row.doc_id
    if len(set(mapping.values())) != len(mapping):
        raise ValueError("多个理想物理单据不得覆盖同一实际单据")
    sources = {doc.doc_id: doc for doc in physical}
    for document in attachments:
        parent = sources.get(document.source_doc_id)
        if (
            parent is None
            or document.file_name != parent.file_name
            or document.sha256 != parent.sha256
            or document.pages != parent.pages
        ):
            raise ValueError("合成附件必须明确绑定同文件、同哈希的物理父单据")
    with Session(repo.engine) as session:
        case, _ = _fresh(session, repo, case_id)
        if case.review_date != truth.review_date.isoformat():
            raise ValueError("预置审核日与本次立案基准日不一致")
    if stage != "after_docs":
        shorts = {row.doc_id: short for short, row in service.docs.documents(case_id).items()}
        for document in truth.documents:
            if document.doc_type.value == "credit_approval":
                identifier = mapping[document.source_doc_id or document.doc_id]
                for page in document.source_pages or range(1, document.pages + 1):
                    service.docs.lines(case_id, shorts[identifier], page)

    with transaction(repo.engine) as session:
        case, run_id = _fresh(session, repo, case_id)
        current_documents = []
        for document in physical:
            row = session.get(DocumentRow, mapping[document.doc_id])
            current = Document.model_validate_json(row.payload)
            current.doc_type, current.version_label, current.classify_confidence = (
                document.doc_type,
                document.version_label,
                1,
            )
            row.payload = current.model_dump_json()
            session.add(row)
            current_documents.append(current)
        session.flush()
        for document in attachments:
            parent_row = session.get(DocumentRow, mapping[document.source_doc_id])
            child, created = create_segment(
                session, parent_row, document.doc_type, document.version_label, document.source_pages, 1
            )
            if not created:
                raise ValueError("预置附件已经存在")
            mapping[document.doc_id] = child.doc_id
            current_documents.append(Document.model_validate_json(child.payload))
        session.flush()

        def remap(value: Any) -> Any:
            if isinstance(value, list):
                return [remap(child) for child in value]
            if isinstance(value, dict):
                result = {}
                for key, child in value.items():
                    if key in {"doc_id", "source_doc_id"}:
                        result[key] = mapping.get(child, child)
                    elif key == "case_id" and child == truth.case_id:
                        result[key] = case_id
                    elif key == "cond_id" and isinstance(child, str) and child.startswith(truth.case_id + ":cond:"):
                        result[key] = case_id + child[len(truth.case_id) :]
                    else:
                        result[key] = remap(child)
                return result
            return value

        payload = remap(truth.model_dump(mode="json"))
        payload["case_id"] = case_id
        payload["documents"] = [doc.model_dump(mode="json") for doc in current_documents]
        if stage == "after_docs":
            payload["approval_conditions"] = []
        models = {}
        for child in payload.values():
            for item in child if isinstance(child, list) else [child]:
                if isinstance(item, dict) and "doc_id" in item and "file_name" not in item:
                    models[item["doc_id"]] = item
        for current in current_documents:
            row = session.get(DocumentRow, current.doc_id)
            session.add(
                ClassificationRow(
                    case_id=case_id,
                    doc_id=row.doc_id,
                    actor="synthetic_eval_seed",
                    at=now(),
                    payload=json.dumps(
                        {"code": MARKER, "document": current.model_dump(mode="json")}, ensure_ascii=False
                    ),
                )
            )
            fields = load_spec(current.doc_type.value) if current.doc_type.value != "other" else []
            model = models.get(row.doc_id, {})
            keys = [spec.key for spec in fields] + [f"seals.{key}" for key in model.get("seals", {})]
            for key in keys:
                value = model
                for part in key.split("."):
                    value = value.get(part, {}) if isinstance(value, dict) else {}
                evidence = value.get("evidence") if isinstance(value, dict) else None
                confidence = value.get("confidence", 1) if isinstance(value, dict) else 1
                primitive = _value(value) if value != {} else None
                stored = {
                    "doc_id": row.doc_id,
                    "key": key,
                    "value": primitive,
                    "evidence": evidence,
                    "confidence": confidence,
                    "refs": [],
                    "text": "",
                    "note": MARKER + ": 理想阶段预置，不计入录入准确率",
                    "grounding": "synthetic_eval_seed",
                    "line_evidence": {},
                }
                session.add(
                    FieldValueRow(
                        case_id=case_id, doc_id=row.doc_id, key=key, payload=json.dumps(stored, ensure_ascii=False)
                    )
                )
                session.add(
                    FieldSubmissionRow(
                        case_id=case_id,
                        doc_id=row.doc_id,
                        key=key,
                        actor="synthetic_eval_seed",
                        at=now(),
                        input_json=json.dumps(
                            {"code": MARKER, "source_case_id": truth.case_id, "field": key}, ensure_ascii=False
                        ),
                        accepted=True,
                        code=MARKER,
                        reason="评测预置，不是模型抽取或引用校验结果",
                    )
                )
        case.facts_json = CaseFacts.model_validate(payload).model_dump_json()
        case.status, case.report_json = "reviewing", None
        session.add(case)
        repo._event(
            session,
            case_id,
            "合成单角色评测阶段预置",
            kind="evaluation",
            detail={"synthetic_seed": True, "stage": stage},
        )
    if stage in {"after_conditions", "after_review"}:
        receipt_hash = service._condition_hash(case_id)
        with transaction(repo.engine) as session:
            session.add(ConditionReceiptRow(case_id=case_id, source_hash=receipt_hash))
    if stage == "after_review":
        from loanreview.harness.roles import load_task_graph
        from loanreview.mcp_server.agent_guards import AgentPrincipal
        from loanreview.rules import registry

        specs = registry.all_specs()
        for task in load_task_graph():
            owner = task["assignee"]
            checks = [
                cid
                for cid, spec in specs.items()
                if spec.owner_role == owner and (cid == "C-APR-002") == (task["task_id"] == "cond_close")
            ]
            principal = AgentPrincipal(owner, case_id, run_id)
            for check_id in checks:
                semantic = specs[check_id].kind.value != "deterministic"
                tool = "semantic_judge" if semantic else "checks_run"
                args = {
                    "case_id": case_id,
                    "actor": owner,
                    **({"check_id": check_id} if semantic else {"check_ids": [check_id]}),
                }
                result = service.dispatch(tool, args, principal=principal)
                if not result["ok"]:
                    raise ValueError(f"评测前置检查失败：{check_id}/{result['error']['code']}")
        service._draft(AgentPrincipal("chief_reviewer", case_id, run_id), "合成单角色评测的真实本地前置检查")
