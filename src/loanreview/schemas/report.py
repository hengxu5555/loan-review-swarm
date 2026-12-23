"""放款审核意见书与评测标准答案。"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import DocType, FindingStatus, Severity, utcnow
from .finding import CheckSpec, Finding


class Verdict(StrEnum):
    APPROVE = "approve"  # 建议放款
    APPROVE_AFTER_DOCS = "approve_after_docs"  # 补件后放款
    REJECT = "reject"  # 不予放款
    ESCALATE = "escalate"  # 存在未裁决项，提交人工


def derive_verdict(
    findings: list[Finding], specs: dict[str, CheckSpec], *, unresolved_escalations: bool = False
) -> Verdict:
    """确定性结论推导。意见书结论只能由本函数给出，蜂群不得自行决定。"""
    if unresolved_escalations or not findings or not specs or set(specs) - {f.check_id for f in findings}:
        return Verdict.ESCALATE
    effective = [f for f in findings if f.status != FindingStatus.NOT_APPLICABLE]
    if any(f.status == FindingStatus.NEEDS_HUMAN for f in effective):
        return Verdict.ESCALATE
    fails = [f for f in effective if f.status == FindingStatus.FAIL]
    if any(f.severity == Severity.BLOCKER and not specs[f.check_id].remediable for f in fails):
        return Verdict.REJECT
    if fails:
        return Verdict.APPROVE_AFTER_DOCS if all(specs[f.check_id].remediable for f in fails) else Verdict.REJECT
    return Verdict.APPROVE


class MissingDoc(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc_type: DocType
    reason: str
    check_id: str


class ReviewReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    verdict: Verdict
    summary: str = Field(max_length=600)  # 主审起草，审核员可改
    findings: list[Finding]
    missing_docs: list[MissingDoc] = Field(default_factory=list)
    policies_applied: list[str] = Field(default_factory=list)
    human_decisions: list[str] = Field(default_factory=list)  # decision_id
    orchestration: Literal["pipeline", "swarm"]
    generated_at: datetime = Field(default_factory=utcnow)
    markdown: str = ""


class ExpectedFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    check_id: str
    status: FindingStatus
    doc_type: DocType | None = None
    field_key: str | None = None
    page: int | None = None
    note: str = ""


class GroundTruth(BaseModel):
    """datagen 生成，evals 读取。只描述“应查出什么”，不含任何实现细节。"""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    split: Literal["dev", "test", "evolution"]
    scenario: str
    injected_defects: list[str]
    expected_findings: list[ExpectedFinding]
    expected_verdict: Verdict
    # evolution 集专用：在应用了这些口径之后，期望的结论
    expected_after_policies: dict[str, Verdict] = Field(default_factory=dict)
