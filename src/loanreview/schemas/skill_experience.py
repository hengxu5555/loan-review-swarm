"""Append-only method suggestions; no authority over review rules or verdicts."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SkillId = Literal[
    "lr-chief", "lr-conditions", "lr-condition", "lr-doc-clerk", "lr-completeness", "lr-contract", "lr-payment"
]
SkillExperienceStatus = Literal["proposed", "active", "rejected", "retired"]


class SkillExperienceChange(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    section: Literal["method", "wording"]
    action: Literal["append"] = "append"
    content: str = Field(min_length=5, max_length=4000)
    target: Literal["experience_notes"] = "experience_notes"


class SkillExperience(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    id: str
    skill_id: SkillId
    source: Literal["sdk", "human_decision"]
    run_id: str
    case_id: str
    decision_id: str | None = None
    context: str = Field(min_length=1, max_length=6000)
    change: SkillExperienceChange
    score: float | None = Field(default=None, allow_inf_nan=False)
    status: SkillExperienceStatus = "proposed"
    version: int = Field(default=1, ge=1)
    actor: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=2, max_length=2000)
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def valid_source(self) -> "SkillExperience":
        if (self.source == "human_decision") != bool(self.decision_id):
            raise ValueError("人工经验必须绑定裁决来源，SDK草案不得伪造人工裁决")
        return self


class SkillExperienceSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    case_id: str
    created_at: datetime
    content_hash: str = Field(min_length=64, max_length=64)
    items: list[SkillExperience]
