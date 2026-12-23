"""公共枚举与证据模型。所有坐标统一为 PDF 坐标系：单位 pt，左上角为原点，页码从 1 开始。"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DocType(StrEnum):
    CREDIT_APPROVAL = "credit_approval"  # 授信批复
    LOAN_CONTRACT = "loan_contract"  # 借款合同
    GUARANTEE_CONTRACT = "guarantee_contract"  # 保证合同
    MORTGAGE_CONTRACT = "mortgage_contract"  # 抵押合同
    DRAWDOWN_APPLICATION = "drawdown_application"  # 提款申请书
    ENTRUSTED_PAYMENT_APPLICATION = "entrusted_payment_application"  # 受托支付申请书
    TRADE_CONTRACT = "trade_contract"  # 交易（购销）合同
    INVOICE = "invoice"  # 发票
    PAYEE_ACCOUNT = "payee_account"  # 收款人账户信息
    PAYEE_LICENSE = "payee_license"  # 收款方营业执照
    BOARD_RESOLUTION = "board_resolution"  # 股东会/董事会决议
    OTHER = "other"


class Severity(StrEnum):
    BLOCKER = "blocker"  # 不满足即不得放款
    MAJOR = "major"  # 原则上不得放款，可补件或经审批
    MINOR = "minor"  # 瑕疵，提示即可
    INFO = "info"


class FindingStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    WARN = "warn"
    NEEDS_HUMAN = "needs_human"
    NOT_APPLICABLE = "not_applicable"


class CheckKind(StrEnum):
    DETERMINISTIC = "deterministic"
    SEMANTIC = "semantic"
    VISUAL = "visual"


class CaseStatus(StrEnum):
    RECEIVED = "received"
    INGESTED = "ingested"
    EXTRACTED = "extracted"
    REVIEWING = "reviewing"
    AWAITING_HUMAN = "awaiting_human"
    DRAFTED = "drafted"
    DECIDED = "decided"
    FAILED = "failed"


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class BBox(FrozenModel):
    x0: float = Field(ge=0, allow_inf_nan=False)
    y0: float = Field(ge=0, allow_inf_nan=False)
    x1: float = Field(ge=0, allow_inf_nan=False)
    y1: float = Field(ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _ordered(self) -> BBox:
        if self.x1 < self.x0 or self.y1 < self.y0:
            raise ValueError("bbox must satisfy x0<=x1 and y0<=y1")
        return self


class Evidence(FrozenModel):
    """一条证据：指向某份单据某页的某段原文。"""

    doc_id: str
    page: int = Field(ge=1)
    bbox: BBox | None = None
    text: str = Field(max_length=2000)
    field_key: str | None = None
    ref: str | None = None


T = TypeVar("T")


class Fact(BaseModel, Generic[T]):
    """带证据的事实值。规则只读 value，引用 evidence 生成 Finding。"""

    model_config = ConfigDict(extra="forbid")

    value: T | None = None
    evidence: Evidence | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

    @property
    def present(self) -> bool:
        return self.value is not None and (not isinstance(self.value, str) or bool(self.value.strip()))


ProducerKind = Literal["rule", "semantic", "agent", "human", "policy"]


class Producer(FrozenModel):
    kind: ProducerKind
    name: str  # 规则ID / 成员名 / 审核员ID / 口径ID
    version: str = "1"


def utcnow() -> datetime:
    return datetime.now(UTC)
