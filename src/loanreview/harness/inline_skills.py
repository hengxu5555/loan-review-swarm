"""Disable SDK Skill discovery while role-approved methods are inlined.

An explicit SkillUseRail subclass also prevents factory.py from auto-mounting
workspace-wide skills. Unlike an empty-directory SkillUseRail, this does not
raise 'skills_dir is empty' on every actual model invocation.
"""
from typing import Any

from openjiuwen.harness.rails.skills.skill_use_rail import SkillUseRail
from openjiuwen.harness.schema.deep_agent_spec import RailSpec
from pydantic import Field


class InlineOnlySkillRail(SkillUseRail):  # type: ignore[misc]
    def __init__(self) -> None:
        super().__init__(skills_dir=[], include_tools=False, skill_mode="all")

    def init(self, agent: Any) -> None:
        pass

    def uninit(self, agent: Any) -> None:
        pass

    async def before_invoke(self, ctx: Any) -> None:
        pass

    async def before_model_call(self, ctx: Any) -> None:
        pass

    async def after_invoke(self, ctx: Any) -> None:
        pass

    async def refresh_skill_prompt(self, ctx: Any) -> None:
        pass

    def mount_skill_root(self, directory: Any) -> Any:
        raise PermissionError("本运行只允许宿主内联的角色Skill，禁止动态加载")


class InlineSkillSpec(RailSpec):  # type: ignore[misc]
    """Reserve the SDK's Skill slot without changing its global registry.

    agent_teams 0.1.22 adds a shared library and fallback tools unless a
    built-in Skill declaration is present. Keep the serialized declaration
    empty and build only the in-process, inert rail for this application.
    """

    type: str = "core.skill_use"
    params: dict[str, Any] = Field(
        default_factory=lambda: {"skills_dir": [], "include_tools": False, "skill_mode": "all"}
    )

    def build(self, **kwargs: Any) -> InlineOnlySkillRail:
        return InlineOnlySkillRail()
