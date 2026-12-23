from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from loanreview.schemas import CheckSpec, Document, Finding, HumanDecision, Policy
from loanreview.schemas.skill_experience import SkillExperience, SkillExperienceChange, SkillId


class CaseSummary(BaseModel):
    case_id: str
    review_date: str
    status: str
    orchestration: str
    borrower: str
    amount: str | None
    verdict: str | None
    pending_count: int
    created_at: str


class UiEvent(BaseModel):
    id: int = 0
    run_id: str
    ts: str
    case_id: str
    kind: str
    member: str | None = None
    title: str
    detail: dict[str, Any] = Field(default_factory=dict)
    severity: str = "info"


class CaseDetail(BaseModel):
    case: CaseSummary
    documents: list[Document]
    checks: list[CheckSpec]
    events: list[UiEvent]


class Capabilities(BaseModel):
    swarm: bool = False
    ocr: bool = False
    llm: bool = False


class HealthResponse(BaseModel):
    status: str = "ok"
    capabilities: Capabilities = Field(default_factory=Capabilities)
    demo: bool = True
    capability_notes: dict[str, str] = Field(default_factory=dict)


class Sample(BaseModel):
    id: str
    label: str
    description: str


class SampleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sample: str = Field(pattern=r"^(dev-\d{3}|evolution-\d{3})$")


class UploadContext(BaseModel):
    review_date: date


class ReviewRequest(BaseModel):
    mode: Literal["pipeline", "swarm"] = "pipeline"


class RunResponse(BaseModel):
    run_id: str
    case_id: str
    mode: str
    status: str


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reviewer: str = Field(default="本地审核员", min_length=1, max_length=80)
    action: Literal["CONFIRM", "OVERRIDE_PASS", "OVERRIDE_FAIL", "REQUEST_DOCS"]
    comment: str = Field(min_length=2, max_length=2000)
    promote_to_policy: bool = False

    @field_validator("reviewer", "comment")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("不能仅包含空白")
        return value.strip()


class DecisionResponse(BaseModel):
    decision: HumanDecision
    finding: Finding
    policy: Policy | None = None


class ReviewerRequest(BaseModel):
    reviewer: str = Field(default="本地审核员", min_length=1, max_length=80)
    expected_version: int = Field(ge=1)


class EvalReport(BaseModel):
    id: str
    split: str
    mode: str
    created_at: str
    metrics: dict[str, float | int | None]
    limitations: list[str] = Field(default_factory=list)
    cases: int
    profile: str = ""


class Skill(BaseModel):
    name: str
    description: str
    status: Literal["available", "pending"]
    entries: int = 0
    role: str = ""
    label: str = ""


class SkillDetail(BaseModel):
    name: str
    role: str = ""
    content: str
    files: list[str]
    entries: int = 0
    status: Literal["available", "pending"] = "available"


class PolicyDryRunItem(BaseModel):
    case_id: str
    before: str
    after: str


class CaseList(BaseModel):
    items: list[CaseSummary]
    count: int


class SampleList(BaseModel):
    items: list[Sample]
    count: int


class CheckList(BaseModel):
    items: list[CheckSpec]
    count: int


class FindingList(BaseModel):
    items: list[Finding]
    count: int


class PolicyList(BaseModel):
    items: list[Policy]
    count: int


class EvalList(BaseModel):
    items: list[EvalReport]
    count: int


class SkillList(BaseModel):
    items: list[Skill]
    count: int


class DryRunList(BaseModel):
    items: list[PolicyDryRunItem]
    count: int


class SkillExperienceList(BaseModel):
    items: list[SkillExperience]
    count: int


class SkillExperienceDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision_id: str = Field(min_length=1, max_length=80)
    skill_id: SkillId
    change: SkillExperienceChange


class SkillExperienceReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reviewer: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=2, max_length=2000)
    expected_version: int = Field(ge=1)


class SkillDecisionSource(BaseModel):
    decision_id: str
    case_id: str
    run_id: str
    check_id: str
    reviewer: str
    comment: str
    at: str


class SkillDecisionSourceList(BaseModel):
    items: list[SkillDecisionSource]
    count: int
