"""SDK 运行时配置：只从环境变量（.env）读取，密钥不进代码与日志。"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelAlias(BaseSettings):
    provider: str = "OpenAI"          # openJiuwen ProviderType：OpenAI / DashScope / DeepSeek / SiliconFlow / ...
    api_base: str
    api_key: SecretStr
    model: str
    temperature: float = 0.1


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_nested_delimiter="__", extra="ignore")

    # 智能体模型别名（角色卡 model 字段引用）
    main: ModelAlias = Field(alias="LR_MODEL_MAIN")
    reader: ModelAlias = Field(alias="LR_MODEL_READER")
    judge: ModelAlias | None = Field(default=None, alias="LR_MODEL_JUDGE")
    vlm: ModelAlias | None = Field(default=None, alias="LR_MODEL_VLM")
    tool_models_enabled: bool = Field(default=False, alias="LR_TOOL_MODELS_ENABLED")
    tool_timeout_s: float = Field(default=45, gt=0, le=300, alias="LLM_TIMEOUT_SECONDS")
    ocr_backend: Literal["none", "tesseract", "vlm"] = Field(default="none", alias="OCR_BACKEND")
    semantic_threshold: float = Field(default=0.85, ge=0, le=1, alias="SEMANTIC_THRESHOLD")

    # MCP 服务（SDK 运行时用 streamable-http；每个角色连 /r/<role>/mcp，只看到自己的工具）
    mcp_host: str = Field(default="127.0.0.1", alias="LR_MCP_HOST")
    mcp_port: int = Field(default=8765, alias="LR_MCP_PORT")

    lr_home: Path = Field(default=Path("var/lr"), alias="LR_HOME")
    openjiuwen_home: Path = Field(default=Path("var/openjiuwen"), alias="OPENJIUWEN_HOME")

    token_budget: int = Field(default=600_000, alias="SWARM_TOKEN_BUDGET")
    case_timeout_s: int = Field(default=900, alias="SWARM_CASE_TIMEOUT_S")
    skill_evolution_enabled: bool = Field(default=False, alias="LR_SKILL_EVOLUTION_ENABLED")
    flow_sequential_roles: bool = Field(default=False, alias="LR_FLOW_SEQUENTIAL_ROLES")
    flow_segment_documents: bool = Field(default=False, alias="LR_FLOW_SEGMENT_DOCUMENTS")
    compression_after_iteration: int = Field(default=0, ge=0, alias="LR_COMPRESSION_AFTER_ITERATION")

    def mcp_url(self, role: str) -> str:
        return f"http://{self.mcp_host}:{self.mcp_port}/r/{role}/mcp"
