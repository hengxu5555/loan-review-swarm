"""TL-T1: input contracts for the 25-tool agent protocol."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from loanreview.schemas.common import DocType
from loanreview.schemas.facts import ConditionCategory


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CaseInput(ToolInput):
    case_id: str


class CaseActorInput(CaseInput):
    actor: str


class PageInput(ToolInput):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=50)


class CaseOpenInput(ToolInput):
    path: str
    actor: str
    review_date: str | None = None


class OverviewInput(CaseInput, PageInput):
    pass


class DocReadInput(CaseInput):
    doc: str
    pages: str = "1"


class DocSearchInput(CaseInput):
    query: str = Field(min_length=1, max_length=200)
    docs: list[str] | None = None
    limit: int = Field(default=20, ge=1, le=50)


class DocClassifyInput(CaseActorInput):
    doc: str
    doc_type: DocType
    version: Literal["approved", "signed", "na"]
    evidence: list[str] = Field(min_length=1, max_length=20)
    pages: list[Annotated[int, Field(ge=1, strict=True)]] | None = Field(
        default=None, min_length=1, max_length=200,
        description="夹带其他类型附件时指定其原始页码，登记为独立逻辑单据并保留父材料。",
    )


class SealInput(CaseActorInput):
    doc: str


class FieldSpecInput(ToolInput):
    doc_type: DocType


class FieldInput(ToolInput):
    key: str = Field(min_length=1, max_length=100)
    value: Any
    refs: list[str] = Field(default_factory=list, max_length=30)
    note: str = Field(default="", max_length=1000)


class FieldsSubmitInput(CaseActorInput):
    doc: str
    fields: list[FieldInput] = Field(min_length=1, max_length=30)


class FieldsGetInput(CaseInput, PageInput):
    doc: str | None = None
    keys: list[str] | None = None


class ConditionInput(ToolInput):
    text: str = Field(min_length=1, max_length=1500)
    category: ConditionCategory
    required_doc_types: list[DocType] = Field(default_factory=list)
    bound_check_id: str | None = None
    refs: list[str] = Field(min_length=1, max_length=20)
    confidence: float = Field(ge=0, le=1)


class ConditionsSubmitInput(CaseActorInput):
    conditions: list[ConditionInput] = Field(max_length=30)


class ChecksListInput(PageInput):
    owner: str | None = None


class ChecksRunInput(CaseActorInput):
    check_ids: list[str] = Field(min_length=1, max_length=20)


class SemanticInput(CaseActorInput):
    check_id: str


class FindingsInput(CaseInput, PageInput):
    open_only: bool = False
    group: str | None = None
    owner: str | None = None


class FindingInput(CaseInput):
    finding_id: str


class AnnotateInput(FindingInput):
    actor: str
    note: str = Field(min_length=1, max_length=600)
    suspect_extraction: bool = False


class EscalateInput(FindingInput):
    actor: str
    question: str = Field(min_length=2, max_length=200)


class DecisionInput(FindingInput):
    actor: str
    action: Literal["CONFIRM", "OVERRIDE_PASS", "OVERRIDE_FAIL", "REQUEST_DOCS"]
    comment: str = Field(min_length=2, max_length=2000)
    promote_to_policy: bool = False


class PolicySearchInput(PageInput):
    check_id: str


class PolicyProposeInput(ToolInput):
    decision_id: str
    actor: str


class PolicyActivateInput(ToolInput):
    policy_id: str
    actor: str


class ReportDraftInput(CaseActorInput):
    summary: str = Field(max_length=600)


TOOL_INPUTS: dict[str, type[ToolInput]] = {
    "case_open": CaseOpenInput, "case_overview": OverviewInput, "doc_read": DocReadInput,
    "doc_search": DocSearchInput, "doc_classify": DocClassifyInput, "seal_inspect": SealInput,
    "field_spec": FieldSpecInput, "fields_submit": FieldsSubmitInput, "fields_get": FieldsGetInput,
    "conditions_candidates": CaseInput, "conditions_submit": ConditionsSubmitInput,
    "checks_list": ChecksListInput, "checks_run": ChecksRunInput, "semantic_judge": SemanticInput,
    "findings_list": FindingsInput, "finding_detail": FindingInput, "finding_annotate": AnnotateInput,
    "finding_escalate": EscalateInput, "decision_record": DecisionInput, "policy_search": PolicySearchInput,
    "policy_propose": PolicyProposeInput, "policy_activate": PolicyActivateInput, "report_draft": ReportDraftInput,
    "report_render": CaseActorInput, "report_finalize": CaseActorInput,
}
