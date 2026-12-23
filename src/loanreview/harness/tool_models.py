"""Explicit host-to-tool configuration, never serialized to reports or logs."""

from __future__ import annotations

from typing import Any

from loanreview.config import ModelEndpoint
from loanreview.config import Settings as ServiceSettings
from loanreview.harness.settings import Settings


def effective_service_settings(config: ServiceSettings) -> ServiceSettings:
    """Canonical judge selection shared by the parent Repository and MCP child."""
    if config.lr_model_judge is None:
        return config.model_copy(deep=True)
    judge = config.lr_model_judge
    return config.model_copy(update={
        "llm_provider": judge.provider, "llm_api_base": judge.api_base,
        "llm_api_key": judge.api_key, "llm_model_main": judge.model,
    }, deep=True)


def service_overrides(settings: Settings | None) -> dict[str, Any]:
    if settings is None:
        return {"llm_enabled": False, "ocr_backend": "none"}
    aliases = {
        name: ModelEndpoint.model_validate(alias.model_dump(exclude={"temperature"})) if alias else None
        for name, alias in (("lr_model_judge", settings.judge), ("lr_model_vlm", settings.vlm))
    }
    values = {
        **aliases,
        "llm_provider": "OpenAI",
        "llm_api_base": "",
        "llm_api_key": "",
        "llm_model_main": "",
        "llm_enabled": settings.tool_models_enabled,
        "llm_timeout_seconds": settings.tool_timeout_s,
        "ocr_backend": settings.ocr_backend,
        "semantic_pass_threshold": settings.semantic_threshold,
        "swarm_token_budget": settings.token_budget,
    }
    # In-process semantic tools use the same selected judge as the child process.
    if settings.judge is not None:
        values.update(
            llm_provider=settings.judge.provider, llm_api_base=settings.judge.api_base,
            llm_api_key=settings.judge.api_key, llm_model_main=settings.judge.model,
        )
    return values
