"""Explicit synthetic business background; never load field or verdict answers here."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import select

from loanreview.schemas import CaseFacts, InvoiceRegistryEntry
from loanreview.store.db import transaction
from loanreview.store.models import CaseRow, InvoiceRow, RunRow
from loanreview.store.repository import Repository


class EvaluationContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    synthetic: Literal[True]
    entrusted_payment_threshold: Decimal | None = Field(default=None, gt=0)
    invoice_registry: list[InvoiceRegistryEntry] = Field(default_factory=list, max_length=1000)
    allow_invoice_deferral: bool = Field(default=False, strict=True)


def parse_context(raw: Any) -> EvaluationContext:
    return EvaluationContext.model_validate(raw)


def load_context(case_dir: Path) -> tuple[EvaluationContext, str | None]:
    path = case_dir / "evaluation_context.json"
    if not path.exists():
        return parse_context({"synthetic": True}), None
    if path.is_symlink() or path.stat().st_size > 1_000_000:
        raise ValueError("评测业务背景须为有界普通JSON文件")
    content = path.read_bytes()
    return parse_context(json.loads(content)), hashlib.sha256(content).hexdigest()


def apply_context(repo: Repository, context: EvaluationContext, *, case_id: str | None = None) -> None:
    with transaction(repo.engine) as session:
        case = session.get(CaseRow, case_id) if case_id else None
        if case_id and (case is None or session.exec(select(RunRow).where(RunRow.case_id == case_id)).first()):
            raise ValueError("业务背景只能应用于已注册且从未开始运行的案件")
        for item in context.invoice_registry:
            if case_id is not None and item.case_id == case_id:
                raise ValueError("历史发票不能伪装为当前案件")
            old = session.get(InvoiceRow, item.invoice_no)
            if old is not None and (old.case_id != item.case_id or Decimal(old.amount) != item.amount_with_tax):
                raise ValueError("显式历史发票与已有登记冲突")
            if old is None:
                session.add(InvoiceRow(
                    invoice_no=item.invoice_no, case_id=item.case_id, amount=str(item.amount_with_tax),
                ))
        if case is not None:
            facts = CaseFacts.model_validate_json(case.facts_json)
            facts.entrusted_payment_threshold = context.entrusted_payment_threshold
            facts.allow_invoice_deferral = context.allow_invoice_deferral
            facts.invoice_registry = repo._invoice_registry(session, case.case_id)
            case.facts_json = facts.model_dump_json()
            session.add(case)
    repo.settings.entrusted_payment_threshold = context.entrusted_payment_threshold
