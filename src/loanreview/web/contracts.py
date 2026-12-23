from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(Input):
    password: str = Field(min_length=1, max_length=512)


class StartRun(Input):
    sample_id: str | None = Field(default=None, pattern=r"^(dev|evolution)-\d{3}$")
    upload_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    review_date: date
    mode: Literal["team", "flow"] = "team"
    inherit_run_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")

    @model_validator(mode="after")
    def exactly_one(self):
        if bool(self.sample_id) == bool(self.upload_id):
            raise ValueError("请选择一个样例或一个上传材料包")
        return self


class Message(Input):
    message: str = Field(min_length=1, max_length=4000)


class Confirm(Input):
    approved: bool = Field(strict=True)
    reviewer: str = Field(min_length=1, max_length=80)
    feedback: str = Field(default="", max_length=2000)
    args_sha: str = Field(pattern=r"^[a-f0-9]{64}$")
    resource_version: str = Field(pattern=r"^[a-f0-9]{64}$")


class Action(Input):
    tool: Literal["decision_record", "policy_activate", "report_finalize"]
    arguments: dict[str, Any]


class Review(Input):
    reviewer: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=2, max_length=2000)
    expected_version: int = Field(ge=1)


class DraftReport(Input):
    summary: str = Field(default="", max_length=600)
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    refresh_stale: bool = Field(default=False, strict=True)
