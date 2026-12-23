from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from loanreview.harness.roles import REPO

from .boundary import origin_tuple


class WebSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LR_WEB_", env_file=None, extra="ignore")
    home: Path = REPO / "var/web"
    samples_dir: Path = REPO / "data/v2"
    reports_dir: Path = REPO / "evals/reports"
    static_dir: Path = REPO / "web/dist"
    access_password: SecretStr = SecretStr("")
    secure_cookie: bool = False
    public_origin: str | None = None

    @field_validator("public_origin")
    @classmethod
    def validate_origin(cls, value):
        if value == "":
            return None
        if value is not None:
            origin_tuple(value)
        return value

    session_hours: int = Field(default=12, ge=1, le=24)
    max_concurrency: int = Field(default=2, ge=1, le=2)
    max_queued: int = Field(default=20, ge=1, le=100)
    daily_token_budget: int | None = Field(default=None, ge=1)
    daily_runs: int = Field(default=50, ge=1, le=1000)
    upload_bytes: int = Field(default=40 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024)
    test_mode: bool = False
