"""Local demo configuration. Model settings are optional until model integration is enabled."""

from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelEndpoint(BaseModel):
    provider: str = "OpenAI"
    api_base: str = ""
    api_key: SecretStr = SecretStr("")
    model: str = ""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True, env_nested_delimiter="__")

    db_url: str = "sqlite:///./var/loanreview.db"
    data_dir: Path = Path("data")
    lr_home: Path | None = None
    lr_allowed_roots: str = ""
    lr_model_judge: ModelEndpoint | None = None
    lr_model_vlm: ModelEndpoint | None = None
    var_dir: Path = Path("var")
    orchestration_mode: Literal["pipeline", "swarm"] = "pipeline"
    entrusted_payment_threshold: Decimal | None = Field(default=None, gt=0)
    semantic_pass_threshold: float = Field(default=0.85, ge=0, le=1)
    swarm_token_budget: int = Field(default=600000, gt=0)
    swarm_enabled: bool = False
    skill_evolution_enabled: bool = False
    swarm_timeout_seconds: float = Field(default=600, gt=0, le=3600)
    swarm_resume_timeout_seconds: float = Field(default=120, gt=0, le=600)
    llm_provider: str = "OpenAI"
    llm_api_base: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_model_main: str = ""
    llm_model_extract: str = ""
    llm_enabled: bool = False
    llm_timeout_seconds: float = Field(default=45, gt=0, le=300)
    llm_response_format: Literal["json_schema", "json_object"] = "json_schema"
    llm_cache: bool = True
    ocr_backend: Literal["none", "tesseract", "vlm"] = "none"
    ocr_language: str = "chi_sim+eng"
    ocr_tessdata_dir: Path | None = None
    demo_seal_detection: bool = False
    mcp_url: str = "http://127.0.0.1:8000/mcp/"
    mcp_token: SecretStr = SecretStr("")
    mcp_actor: str = "chief_reviewer"
    mcp_case_id: str = ""


settings = Settings()
