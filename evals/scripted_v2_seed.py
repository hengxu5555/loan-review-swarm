"""Eval-only oracle views and strictly whitelisted staged facts import.

This module is not reachable through MCP or normal ingestion. It does not copy
findings, decisions, policies, runs, grants, confirmations or model results.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pdfplumber
from sqlmodel import Session, select

from datagen.build import prepared_case
from datagen.render_v2 import render_document
from loanreview.fields.store import ClassificationRow, FieldSubmissionRow, FieldValueRow
from loanreview.harness.seed import seed_case
from loanreview.mcp_server.agent_service import AgentReviewService, ConditionReceiptRow
from loanreview.schemas import CaseFacts, Document
from loanreview.store.agent_models import AgentCaseRow, AgentCheckStampRow, AgentGrantRow, ToolConfirmationRow
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.db import transaction
from loanreview.store.models import CaseRow, DecisionRow, DocumentRow, FindingRow, PolicyRow, RunRow
from loanreview.store.repository import Repository, now

from .artifacts import load_json, require_development_path
from .graders.common import normalized
from .run_rules_only import truth_with_evidence

PROFILE = "scripted_v2_review"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def mark_repository(repo: Repository) -> None:
    if repo.settings.llm_enabled or repo.settings.ocr_backend != "none":
        raise ValueError("本地理想预置profile必须禁用模型与OCR")
    path = repo.settings.var_dir / "evaluation_profile.json"
    expected = {"profile": PROFILE, "synthetic": True, "truth_mode": True, "model_executed": False}
    with Session(repo.engine) as session:
        occupied = session.exec(select(CaseRow)).first() is not None
    if path.exists():
        if load_json(path) != expected:
            raise ValueError("评测profile标记不匹配")
    elif occupied:
        raise ValueError("不能将已有业务库改标为理想预置profile")
    else:
        write_json(path, expected)


def oracle_view(case_dir: Path, destination: Path, artifacts: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    case_dir, destination = require_development_path(case_dir), require_development_path(destination)
    if destination.exists():
        raise ValueError("数字视图只允许写入新目录")
    manifest = artifacts["manifest"]
    scenario = load_json(case_dir / "scenario.json")
    if scenario.get("id") != manifest["case_id"] or scenario.get("seed") != manifest["seed"]:
        raise ValueError("固定场景与材料种子不一致")
    documents, _unused_registry = prepared_case(scenario, manifest["seed"])
    source = case_dir / "docs" if (case_dir / "docs").is_dir() else case_dir
    if [doc["file_name"] for doc in documents] != [item["file"] for item in manifest["files"]]:
        raise ValueError("数字视图文件集合与来源不同")
    (destination / "docs").mkdir(parents=True)
    transformed = copy.deepcopy(artifacts)
    proof: dict[str, Any] = {
        "profile": PROFILE,
        "synthetic": True,
        "input_mode": "ideal_fields_and_digital_view",
        "is_ocr": False,
        "source_dir": str(case_dir),
        "view_dir": str(destination),
        "source_hashes": {
            name: sha(case_dir / name)
            for name in (
                "scenario.json",
                "manifest.json",
                "render_log.json",
                "facts_truth.json",
                "ground_truth.json",
                "evaluation_context.json",
            )
        },
        "files": [],
    }
    new_hashes = {}
    for doc, original in zip(documents, manifest["files"], strict=True):
        if sha(source / original["file"]) != original["sha256"]:
            raise ValueError("源PDF指纹不匹配，拒绝生成数字视图")
        path = destination / "docs" / original["file"]
        pages, rendered = render_document(path, doc, manifest["case_id"], original["layout"])
        if pages != original["pages"] or rendered != artifacts["render_log"][original["file"]]:
            raise ValueError("数字视图页数或逐字段渲染记录变化，必须停止核查")
        checked = 0
        with pdfplumber.open(path) as pdf:
            if len(pdf.pages) != pages:
                raise ValueError("数字视图PDF实际页数不匹配")
            texts = [normalized(page.extract_text() or "") for page in pdf.pages]
            for entries in rendered.values():
                for entry in entries:
                    if normalized(entry["line_text"]) not in texts[entry["page"] - 1]:
                        raise ValueError("数字视图未能逐字段核实渲染原文")
                    checked += 1
        view_sha = sha(path)
        new_hashes[original["file"]] = view_sha
        proof["files"].append(
            {
                "file": original["file"],
                "source_sha256": original["sha256"],
                "view_sha256": view_sha,
                "pages": pages,
                "verified_render_entries": checked,
                "source_scanned_pages": original["scanned_pages"],
            }
        )
    for item in transformed["manifest"]["files"]:
        item["sha256"], item["scanned_pages"] = new_hashes[item["file"]], []
    for item in transformed["facts"]["documents"]:
        item["sha256"], item["source"] = new_hashes[item["file_name"]], "digital"
    write_json(destination / "manifest.json", transformed["manifest"])
    write_json(destination / "oracle_view.json", proof)
    return transformed, proof


def seed_staging(repo: Repository, view_dir: Path, artifacts: dict[str, Any], context: Any) -> str:
    from .context import apply_context

    mark_repository(repo)
    apply_context(repo, context)
    case_id = open_agent_case(repo, view_dir)
    run = begin_agent_run(repo, case_id)
    facts = truth_with_evidence(artifacts)
    # Host context is an explicit separate source. Do not carry the oracle's
    # historical ledger or configuration fields into the registered case.
    facts.entrusted_payment_threshold = context.entrusted_payment_threshold
    facts.allow_invoice_deferral = context.allow_invoice_deferral
    facts.invoice_registry = list(context.invoice_registry)
    seed_case(
        repo,
        case_id,
        {
            "facts": facts.model_dump(mode="json"),
            "stage": "after_conditions",
            "synthetic": True,
            "truth_mode": True,
            "source_case_id": facts.case_id,
        },
    )
    actual = {doc.file_name: doc for doc in repo.facts(case_id).documents if doc.source_doc_id is None}
    mapping = {doc.doc_id: actual[doc.file_name].doc_id for doc in facts.documents if doc.source_doc_id is None}
    # seed_case stores composite primitive values, so explicitly attach the
    # generator's already-existing atomic evidence to this isolated oracle input.
    with transaction(repo.engine) as session:
        for invoice in facts.invoices:
            identifier = mapping[invoice.doc_id]
            row = session.get(FieldValueRow, (case_id, identifier, "items"))
            if row is None:
                raise ValueError("理想发票项目未进入staging字段表")
            payload = json.loads(row.payload)
            for index, item in enumerate(invoice.items):
                refs = []
                for key in ("name", "amount_with_tax"):
                    evidence = getattr(item, key).evidence
                    if evidence is None:
                        raise ValueError("render_log缺少复合项目证据，不得臆造")
                    ref = f"SYNTHETIC_ORACLE:items.{index}.{key}"
                    refs.append(ref)
                    payload["line_evidence"][ref] = evidence.model_copy(
                        update={"doc_id": identifier, "ref": None}
                    ).model_dump(mode="json")
                payload["value"][index]["refs"] = refs
            row.payload = json.dumps(payload, ensure_ascii=False)
            session.add(row)
            session.add(
                FieldSubmissionRow(
                    case_id=case_id,
                    run_id=run.run_id,
                    doc_id=identifier,
                    key="items",
                    actor="synthetic_eval_oracle_evidence",
                    at=now(),
                    input_json=json.dumps({"source": "render_log", "synthetic": True}),
                    accepted=True,
                    code="SYNTHETIC_ORACLE",
                    reason="恢复生成器已记录的子项证据，不计抽取质量",
                )
            )
    return case_id


def import_staged(
    repo: Repository, staging: Repository, source_case_id: str, view_dir: Path, context: Any, proof_path: Path
) -> str:
    from .context import apply_context

    mark_repository(repo)
    mark_repository(staging)
    apply_context(repo, context)
    case_id = open_agent_case(repo, view_dir)
    if case_id != source_case_id:
        raise ValueError("staging与目标登记材料标识不一致")
    with Session(staging.engine) as source:
        cases, runs = source.exec(select(CaseRow)).all(), source.exec(select(RunRow)).all()
        if len(cases) != 1 or len(runs) != 1 or cases[0].case_id != case_id or runs[0].case_id != case_id:
            raise ValueError("staging必须来自单案单run理想预置")
        if any(
            source.exec(select(table)).first() is not None
            for table in (FindingRow, DecisionRow, PolicyRow, AgentCheckStampRow, AgentGrantRow, ToolConfirmationRow)
        ):
            raise ValueError("staging含结论/政策/授权，禁止导入")
        source_facts_hash = hashlib.sha256(cases[0].facts_json.encode()).hexdigest()
        receipt = source.get(ConditionReceiptRow, case_id)
        if receipt is None:
            raise ValueError("staging缺少条件核验收据")
        original = CaseFacts.model_validate_json(cases[0].facts_json)
        documents = source.exec(select(DocumentRow)).all()
        values = source.exec(select(FieldValueRow)).all()
        submissions = source.exec(select(FieldSubmissionRow)).all()
        classifications = source.exec(select(ClassificationRow)).all()
        if any(
            item.case_id != case_id for group in (documents, values, submissions, classifications) for item in group
        ):
            raise ValueError("staging白名单行包含跨案数据")
        if not values or any(json.loads(item.payload).get("grounding") != "synthetic_eval_seed" for item in values):
            raise ValueError("staging字段不是显式理想预置")
        with transaction(repo.engine) as target:
            case = repo._case(target, case_id)
            binding = target.get(AgentCaseRow, case_id)
            if binding is None or binding.run_id is not None or case.status != "extracted" or case.report_json:
                raise ValueError("目标案件已经开始运行或处理")
            if any(
                target.exec(select(table).where(table.case_id == case_id)).first() is not None
                for table in (
                    RunRow,
                    FindingRow,
                    DecisionRow,
                    FieldValueRow,
                    FieldSubmissionRow,
                    ClassificationRow,
                    ConditionReceiptRow,
                )
            ):
                raise ValueError("目标案件已有录入/检查，不得覆盖")
            registered = target.exec(select(DocumentRow).where(DocumentRow.case_id == case_id)).all()
            by_file = {Document.model_validate_json(row.payload).file_name: row for row in registered}
            physical = [row for row in documents if Document.model_validate_json(row.payload).source_doc_id is None]
            if len(physical) != len(registered):
                raise ValueError("目标物理材料清单变化")
            for row in documents:
                document = Document.model_validate_json(row.payload)
                physical_row = by_file.get(document.file_name)
                current = Document.model_validate_json(physical_row.payload) if physical_row else None
                if (
                    physical_row is None
                    or current is None
                    or (document.sha256, document.pages) != (current.sha256, current.pages)
                ):
                    raise ValueError("目标材料hash/页数与staging不同")
                existing = target.get(DocumentRow, row.doc_id)
                if existing is not None and existing.case_id != case_id:
                    raise ValueError("材料ID属于其他案件")
                if existing is None:
                    target.add(
                        DocumentRow(
                            doc_id=row.doc_id,
                            case_id=case_id,
                            payload=row.payload,
                            path=physical_row.path,
                            blocks_json=row.blocks_json,
                            fields_json="[]",
                        )
                    )
                else:
                    existing.payload = row.payload
                    target.add(existing)
            for value_row in values:
                target.add(FieldValueRow(**value_row.model_dump()))
            for table, rows in ((FieldSubmissionRow, submissions), (ClassificationRow, classifications)):
                for history_row in rows:
                    payload = history_row.model_dump(exclude={"id"})
                    if table is FieldSubmissionRow:
                        payload["run_id"] = None
                    target.add(table(**payload))
            original.entrusted_payment_threshold = context.entrusted_payment_threshold
            original.allow_invoice_deferral = context.allow_invoice_deferral
            original.invoice_registry = repo._invoice_registry(target, case_id)
            case.facts_json = original.model_dump_json()
            target.add(ConditionReceiptRow(case_id=case_id, source_hash=receipt.source_hash))
            # begin_agent_run requires the normal pre-run extracted state.
            target.add(case)
            repo._event(
                target,
                case_id,
                "显式合成理想预置白名单导入",
                kind="evaluation",
                detail={"profile": PROFILE, "synthetic": True, "source_run": runs[0].run_id},
            )
    service = AgentReviewService(repo)
    receipt_hash = service._condition_hash(case_id)
    if receipt_hash != receipt.source_hash:
        raise ValueError("迁移后条件来源哈希不一致，不能启动运行")
    apply_context(repo, context, case_id=case_id)
    write_json(
        proof_path,
        {
            "profile": PROFILE,
            "synthetic": True,
            "case_id": case_id,
            "source_run_not_imported": runs[0].run_id,
            "records": {
                "documents": len(documents),
                "fields": len(values),
                "field_submissions": len(submissions),
                "classifications": len(classifications),
            },
            "source_facts_sha256": source_facts_hash,
            "target_facts_sha256": hashlib.sha256(repo.facts(case_id).model_dump_json().encode()).hexdigest(),
            "copied_findings": 0,
            "copied_policies": 0,
            "copied_capabilities": 0,
        },
    )
    return case_id
