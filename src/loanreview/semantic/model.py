"""Model reports a relation; server validates provenance and derives the status."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from loanreview.llm.structured import ModelUnavailable, StructuredClient, call_structured
from loanreview.rules.helpers import reliable
from loanreview.schemas import CaseFacts, Finding, FindingStatus, Producer
from loanreview.schemas.common import Fact


class Relation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    relation: Literal["compatible", "conflict", "unknown"]
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(min_length=1, max_length=1000)
    evidence_ids: list[str] = Field(min_length=2, max_length=3)


def fields_for(ctx: CaseFacts, finding: Finding) -> list[Fact[Any]]:
    loan = ctx.signed_loan_contract()
    if finding.check_id == "C-USE-001" and ctx.approval and loan and ctx.drawdown:
        return [ctx.approval.purpose, loan.purpose, ctx.drawdown.purpose]
    if finding.check_id == "C-USE-002" and loan:
        for invoice in ctx.invoices:
            for index, item in enumerate(invoice.items):
                if finding.subject_key != f"{invoice.doc_id}:item:{index}":
                    continue
                matches = [
                    t
                    for t in ctx.trade_contracts
                    if invoice.trade_contract_no.present and t.contract_no.value == invoice.trade_contract_no.value
                ]
                if not invoice.trade_contract_no.present and len(ctx.trade_contracts) == 1:
                    matches = ctx.trade_contracts
                if len(matches) == 1:
                    return [item.name, matches[0].subject, loan.purpose]
    if finding.check_id == "C-USE-005" and ctx.payee_license:
        for trade in ctx.trade_contracts:
            if finding.subject_key == trade.doc_id:
                return [ctx.payee_license.business_scope, trade.subject]
    return []


def resolve(ctx: CaseFacts, finding: Finding, client: StructuredClient, threshold: float) -> Finding:
    if finding.status != FindingStatus.NEEDS_HUMAN:
        return finding
    fields = fields_for(ctx, finding)
    if not fields or not all(reliable(f) and f.evidence and f.confidence >= threshold for f in fields):
        return finding
    identifiers = [f"field-{index}" for index in range(len(fields))]
    try:
        response = call_structured(
            client=client,
            schema=Relation,
            prompt=(Path(__file__).parent / "prompts" / "relation.md").read_text(encoding="utf-8"),
            data={
                "check_id": finding.check_id,
                "fields": [
                    {"id": identifier, "value": f.value, "evidence": f.evidence.model_dump(mode="json")}
                    for identifier, f in zip(identifiers, fields, strict=True)
                    if f.evidence
                ],
            },
        )
    except ModelUnavailable as exc:
        return finding.model_copy(update={"message": f"模型服务未完成有效核验（{exc}），保留人工审核。"})
    answer = response.value
    if len(answer.evidence_ids) != len(identifiers) or set(answer.evidence_ids) != set(identifiers):
        return finding.model_copy(update={"message": "模型证据引用不完整或无效，保留人工审核。"})
    confidence = min(answer.confidence, *(f.confidence for f in fields))
    status = FindingStatus.NEEDS_HUMAN
    if confidence >= threshold:
        if answer.relation == "compatible":
            status = FindingStatus.PASS
        elif answer.relation == "conflict":
            status = FindingStatus.FAIL
    return finding.model_copy(
        update={
            "status": status,
            "message": answer.reason,
            "confidence": confidence,
            "producer": Producer(kind="semantic", name=response.model),
        }
    )
