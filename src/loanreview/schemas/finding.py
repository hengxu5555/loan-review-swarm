"""检查项元数据、检查发现、人工裁决。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import CheckKind, DocType, Evidence, FindingStatus, Producer, Severity, utcnow

CheckGroup = Literal[
    "G1_approval",  # 批复条件
    "G2_completeness",  # 材料齐全与有效
    "G3_contract",  # 合同一致性与签章
    "G4_payment",  # 用途与受托支付
    "G5_dates",  # 时效与日期逻辑
]


class CheckSpec(BaseModel):
    """检查项注册信息。由 rules/registry.py 的 @register_check 产生，写入 docs/03-checks.md。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    check_id: str = Field(pattern=r"^C-[A-Z]+-\d{3}$")
    version: str = "1"
    name: str
    group: CheckGroup
    severity: Severity
    kind: CheckKind
    required_doc_types: tuple[DocType, ...] = ()
    needs: tuple[str, ...] = ()
    basis: str  # 依据：公开法规名称或通用审核实践；条款号未核对前写“待核对”
    policy_eligible: bool  # 能否被审核口径放宽。BLOCKER 一律 False
    remediable: bool  # FAIL 时能否通过补件解决（影响意见书结论）
    owner_role: str  # 负责的蜂群成员 member_name

    @model_validator(mode="after")
    def _blocker_not_loosenable(self) -> CheckSpec:
        if self.severity == Severity.BLOCKER and self.policy_eligible:
            raise ValueError(f"{self.check_id}: BLOCKER checks cannot be policy_eligible")
        return self


class Annotation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    author: str  # 成员名或审核员ID
    text: str = Field(max_length=4000)
    at: datetime = Field(default_factory=utcnow)


class Finding(BaseModel):
    """一个检查项在一笔案件上的结论。只追加不修改：改判时新建一条并写 supersedes。"""

    model_config = ConfigDict(extra="forbid")

    finding_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    case_id: str
    check_id: str
    subject_key: str = "case"
    check_version: str = "1"
    status: FindingStatus
    severity: Severity
    title: str
    message: str  # 面向审核员的一句话说明
    expected: str | None = None
    actual: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)  # 仅 semantic/visual 填
    producer: Producer
    policy_refs: list[str] = Field(default_factory=list)  # 生效的口径ID
    annotations: list[Annotation] = Field(default_factory=list)  # 蜂群成员的调查说明
    supersedes: str | None = None
    created_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _fail_needs_evidence(self) -> Finding:
        if self.status in (FindingStatus.FAIL, FindingStatus.WARN) and not self.evidence and not self.expected:
            raise ValueError("FAIL/WARN findings need evidence or an expected value (e.g. a missing document)")
        return self


DecisionAction = Literal["CONFIRM", "OVERRIDE_PASS", "OVERRIDE_FAIL", "REQUEST_DOCS"]


class HumanDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    case_id: str
    finding_id: str
    reviewer: str
    action: DecisionAction
    comment: str = Field(min_length=2, max_length=2000)  # 裁决必须写理由
    promote_to_policy: bool = False
    at: datetime = Field(default_factory=utcnow)
