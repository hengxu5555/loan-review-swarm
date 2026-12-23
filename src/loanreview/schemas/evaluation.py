"""Versioned synthetic evaluation answers; never a runtime facts source."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import DocType
from .report import ExpectedFinding, Verdict


class ExpectedFindingV2(ExpectedFinding):
    human_ok: bool = False
    file: str | None = None
    subject_key: str | None = None


class ExpectedCondition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keywords: list[str] = Field(min_length=1)
    category: Literal["pre_disbursement", "purpose", "guarantee", "amount", "documents", "other"]
    bound_check_id: str | None = None


class OfficerAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    check_id: str
    subject_key: str | None = None
    all_subjects: bool = False
    match: str | None = None
    action: Literal["CONFIRM", "OVERRIDE_PASS", "OVERRIDE_FAIL", "REQUEST_DOCS"]
    comment: str
    promote_to_policy: bool = False


class GroundTruthV2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    split: Literal["dev", "evolution"]
    scenario: str
    injected_defects: list[str]
    expected_verdict: Verdict
    expected_after_policies: dict[str, Verdict] = Field(default_factory=dict)
    schema_version: Literal["synthetic-ground-truth-v2"] = "synthetic-ground-truth-v2"
    synthetic: Literal[True] = True
    review_date: date
    traps: list[str] = Field(default_factory=list)
    expected_findings: list[ExpectedFindingV2]
    expected_conditions: list[ExpectedCondition] = Field(default_factory=list)
    expected_missing_docs: list[DocType] = Field(default_factory=list)
    officer_answers: list[OfficerAnswer] = Field(default_factory=list)

    @model_validator(mode="after")
    def complete_checks(self) -> "GroundTruthV2":
        ids = [finding.check_id for finding in self.expected_findings]
        if len(ids) != 20 or len(set(ids)) != 20:
            raise ValueError("v2 truth requires exactly 20 distinct expected checks")
        return self
