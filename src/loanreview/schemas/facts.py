"""CaseFacts：规则引擎唯一的输入。

由 extraction 层把 ExtractedField 聚合成强类型事实，每个事实都带证据。
规则函数只读 CaseFacts，不接触原始文件、不调用 LLM。
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from .common import DocType, Evidence, Fact
from .document import Document


def _money(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError("金额必须是有限数值")
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


Money = Annotated[Decimal, AfterValidator(_money)]


class _Facts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc_id: str


class SealFacts(BaseModel):
    """签章检测结果。visual 检查项读取。"""

    model_config = ConfigDict(extra="forbid")
    borrower_seal: Fact[bool] = Fact[bool]()
    legal_rep_signature: Fact[bool] = Fact[bool]()
    counterparty_seal: Fact[bool] = Fact[bool]()  # 银行章 / 担保人章 / 卖方章，视单据而定


class ApprovalFacts(_Facts):
    approval_no: Fact[str] = Fact[str]()
    borrower_name: Fact[str] = Fact[str]()
    borrower_uscc: Fact[str] = Fact[str]()
    product: Fact[str] = Fact[str]()  # 如“流动资金贷款”
    credit_limit: Fact[Money] = Fact[Money]()
    used_amount: Fact[Money] = Fact[Money]()  # 已用额度（合成数据给出）
    purpose: Fact[str] = Fact[str]()
    rate_min: Fact[Decimal] = Fact[Decimal]()  # 年化，百分数，如 3.45 表示 3.45%
    rate_max: Fact[Decimal] = Fact[Decimal]()
    term_months_max: Fact[int] = Fact[int]()
    guarantee_types: Fact[str] = Fact[str]()  # 逗号分隔：保证,抵押
    guarantor_names: Fact[str] = Fact[str]()  # 逗号分隔
    valid_from: Fact[date] = Fact[date]()
    valid_to: Fact[date] = Fact[date]()
    approved_date: Fact[date] = Fact[date]()
    conditions_text: list[Fact[str]] = Field(default_factory=list)  # 批复中的放款前提条件原文，一条一项


class LoanContractFacts(_Facts):
    product: Fact[str] = Fact[str]()
    version_label: Literal["approved", "signed", "unknown"] = "unknown"
    contract_no: Fact[str] = Fact[str]()
    borrower_name: Fact[str] = Fact[str]()
    borrower_uscc: Fact[str] = Fact[str]()
    lender_name: Fact[str] = Fact[str]()
    amount: Fact[Money] = Fact[Money]()
    currency: Fact[str] = Fact[str]()
    rate: Fact[Decimal] = Fact[Decimal]()
    term_months: Fact[int] = Fact[int]()
    purpose: Fact[str] = Fact[str]()
    repayment_method: Fact[str] = Fact[str]()
    drawdown_period_end: Fact[date] = Fact[date]()
    signed_date: Fact[date] = Fact[date]()
    key_clauses: dict[str, Fact[str]] = Field(default_factory=dict)  # 条款编号 -> 条款文本，供版本比对
    seals: SealFacts = Field(default_factory=SealFacts)


class GuaranteeContractFacts(_Facts):
    borrower_name: Fact[str] = Fact[str]()
    borrower_uscc: Fact[str] = Fact[str]()
    doc_type: Literal[DocType.GUARANTEE_CONTRACT, DocType.MORTGAGE_CONTRACT]
    contract_no: Fact[str] = Fact[str]()
    guarantor_name: Fact[str] = Fact[str]()
    guarantee_type: Fact[str] = Fact[str]()  # 连带责任保证 / 抵押 ...
    principal_contract_no: Fact[str] = Fact[str]()  # 所担保的主合同编号
    principal_amount: Fact[Money] = Fact[Money]()
    signed_date: Fact[date] = Fact[date]()
    seals: SealFacts = Field(default_factory=SealFacts)


class DrawdownFacts(_Facts):
    borrower_name: Fact[str] = Fact[str]()
    borrower_uscc: Fact[str] = Fact[str]()
    application_date: Fact[date] = Fact[date]()
    amount: Fact[Money] = Fact[Money]()
    purpose: Fact[str] = Fact[str]()
    planned_date: Fact[date] = Fact[date]()
    loan_contract_no: Fact[str] = Fact[str]()
    payment_method: Fact[str] = Fact[str]()  # 受托支付 / 自主支付


class EntrustedPaymentFacts(_Facts):
    payee_name: Fact[str] = Fact[str]()
    payee_account: Fact[str] = Fact[str]()
    payee_bank: Fact[str] = Fact[str]()
    amount: Fact[Money] = Fact[Money]()
    trade_contract_no: Fact[str] = Fact[str]()


class TradeContractFacts(_Facts):
    contract_no: Fact[str] = Fact[str]()
    buyer_name: Fact[str] = Fact[str]()
    seller_name: Fact[str] = Fact[str]()
    subject: Fact[str] = Fact[str]()  # 标的物描述
    amount: Fact[Money] = Fact[Money]()
    paid_amount: Fact[Money] = Fact[Money]()  # 已付款（合成数据给出）
    signed_date: Fact[date] = Fact[date]()
    seller_account: Fact[str] = Fact[str]()
    seller_bank: Fact[str] = Fact[str]()
    seals: SealFacts = Field(default_factory=SealFacts)


class InvoiceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Fact[str] = Fact[str]()
    amount_with_tax: Fact[Money] = Fact[Money]()


class InvoiceFacts(_Facts):
    trade_contract_no: Fact[str] = Fact[str]()
    invoice_no: Fact[str] = Fact[str]()
    invoice_date: Fact[date] = Fact[date]()
    seller_name: Fact[str] = Fact[str]()
    seller_uscc: Fact[str] = Fact[str]()
    buyer_name: Fact[str] = Fact[str]()
    items: list[InvoiceItem] = Field(default_factory=list)
    total_with_tax: Fact[Money] = Fact[Money]()


class PayeeLicenseFacts(_Facts):
    valid_indefinitely: Fact[bool] = Fact[bool]()
    name: Fact[str] = Fact[str]()
    uscc: Fact[str] = Fact[str]()
    business_scope: Fact[str] = Fact[str]()
    valid_to: Fact[date] = Fact[date]()  # None 表示未知；长期必须使用 valid_indefinitely


class PayeeAccountFacts(_Facts):
    name: Fact[str] = Fact[str]()
    account: Fact[str] = Fact[str]()
    bank: Fact[str] = Fact[str]()


class ResolutionFacts(_Facts):
    resolution_date: Fact[date] = Fact[date]()
    matters: Fact[str] = Fact[str]()
    approves_borrowing: Fact[bool] = Fact[bool]()
    approves_guarantee: Fact[bool] = Fact[bool]()


ConditionCategory = Literal["pre_disbursement", "purpose", "guarantee", "amount", "documents", "other"]


class ApprovalCondition(BaseModel):
    """批复条件解析员产出：把批复里的一条自然语言条件变成可检查的结构。"""

    model_config = ConfigDict(extra="forbid")

    cond_id: str  # f"{case_id}:cond:{n}"
    text: str
    category: ConditionCategory
    required_doc_types: list[DocType] = Field(default_factory=list)
    bound_check_id: str | None = None  # 能映射到已有检查项时填写
    evidence: Evidence
    parse_confidence: float = Field(ge=0.0, le=1.0)


class InvoiceRegistryEntry(BaseModel):
    """跨案件发票登记簿：用于 C-USE-006 发票重复使用检查。"""

    model_config = ConfigDict(extra="forbid")
    invoice_no: str
    case_id: str
    amount_with_tax: Money


class CaseFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    entrusted_payment_threshold: Money | None = None
    allow_invoice_deferral: bool = False
    review_date: date  # 审核基准日。演示时固定为材料包里的日期，不取系统时间
    documents: list[Document]
    approval: ApprovalFacts | None = None
    loan_contracts: list[LoanContractFacts] = Field(default_factory=list)  # 可能同时有审批版和签署版
    guarantee_contracts: list[GuaranteeContractFacts] = Field(default_factory=list)
    drawdown: DrawdownFacts | None = None
    entrusted_payment: EntrustedPaymentFacts | None = None
    trade_contracts: list[TradeContractFacts] = Field(default_factory=list)
    invoices: list[InvoiceFacts] = Field(default_factory=list)
    payee_license: PayeeLicenseFacts | None = None
    payee_account: PayeeAccountFacts | None = None
    resolutions: list[ResolutionFacts] = Field(default_factory=list)
    approval_conditions: list[ApprovalCondition] = Field(default_factory=list)
    invoice_registry: list[InvoiceRegistryEntry] = Field(default_factory=list)  # 其他案件已用发票

    def has(self, doc_type: DocType) -> bool:
        return any(d.doc_type == doc_type for d in self.documents)

    def docs_of(self, doc_type: DocType) -> list[Document]:
        return [d for d in self.documents if d.doc_type == doc_type]

    def signed_loan_contract(self) -> LoanContractFacts | None:
        signed = [c for c in self.loan_contracts if c.version_label == "signed"]
        if self.drawdown and self.drawdown.loan_contract_no.present:
            matched = [c for c in signed if c.contract_no.value == self.drawdown.loan_contract_no.value]
            if len(matched) == 1:
                return matched[0]
            return None
        if len(signed) == 1:
            return signed[0]
        return None
