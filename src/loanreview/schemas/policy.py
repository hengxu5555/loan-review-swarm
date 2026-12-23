"""审核口径（Policy）与 DSL。

DSL 只允许一层 all/any 组合，谓词只读 CaseFacts 的字段路径，求值器在 policy/evaluator.py 中实现，
禁止使用 eval/exec。路径语法：点号取属性，`[*]` 表示对列表任一元素成立，例如：
  invoices[*].items[*].name.value
  approval.purpose.value
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import FindingStatus, utcnow

PredicateOp = Literal[
    "eq",
    "ne",
    "in",
    "not_in",
    "contains",
    "contains_any",
    "regex",
    "lte",
    "gte",
    "between",
    "exists",
    "not_exists",
]


class Predicate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = Field(pattern=r"^[a-z_]+(\[\*\])?(\.[a-z_]+(\[\*\])?)*$")
    op: PredicateOp
    value: Any = None


class PolicyWhen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    all: list[Predicate] = Field(default_factory=list)
    any: list[Predicate] = Field(default_factory=list)

    @model_validator(mode="after")
    def _non_empty(self) -> PolicyWhen:
        if not self.all and not self.any:
            raise ValueError("policy condition must contain at least one predicate")
        return self


PolicyStatus = Literal["PROPOSED", "ACTIVE", "RETIRED"]


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_id: str = Field(pattern=r"^P-\d{4}$")
    check_id: str
    title: str = Field(max_length=80)  # 例：“钢材类发票品名与原材料采购用途视为一致”
    when: PolicyWhen
    effect: Literal[FindingStatus.PASS, FindingStatus.WARN, FindingStatus.FAIL]
    rationale: str = Field(min_length=10)
    source_decision_ids: list[str] = Field(min_length=1)
    status: PolicyStatus = "PROPOSED"
    version: int = 1
    created_by: str  # 起草者：agent 成员名或审核员
    approved_by: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    approved_at: datetime | None = None
    hit_count: int = 0

    @model_validator(mode="after")
    def _active_needs_approver(self) -> Policy:
        if self.status == "ACTIVE" and not self.approved_by:
            raise ValueError("ACTIVE policy must have approved_by")
        return self
