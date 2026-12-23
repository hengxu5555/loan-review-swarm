"""ORC-R4.1–4.2: six role-card identities with separate MCP capabilities."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Any

from openjiuwen.agent_teams import LeaderSpec, StorageSpec, TeamLifecycle, TeamMemberSpec, TeamRole
from openjiuwen.agent_teams.schema.build_context import BuildContext
from openjiuwen.agent_teams.schema.deep_agent_spec import DeepAgentSpec, RailSpec, TeamModelConfig
from openjiuwen.agent_teams.team_workspace.models import TeamWorkspaceConfig
from openjiuwen.core.foundation.llm import ModelRequestConfig
from openjiuwen.core.foundation.tool import McpServerConfig
from openjiuwen.harness.schema.deep_agent_spec import register_rail_provider

from loanreview.harness.confirmation import ASK_TOOLS, ConfirmationBroker, StrictConfirmInterruptRail
from loanreview.harness.inline_skills import InlineSkillSpec
from loanreview.harness.roles import RoleCard, load_all, load_task_graph
from loanreview.harness.settings import ModelAlias, Settings
from loanreview.harness.team_prompt import build_team_prompt
from loanreview.harness.trajectory import Trajectory
from loanreview.swarm.control import RunControl
from loanreview.swarm.team_spec import PrivateModelClientConfig, PrivateTeamSpec

MCP_SERVER_NAME = "lr"


def model_tool_name(tool: str) -> str:
    return f"mcp_{MCP_SERVER_NAME}_{tool}"


def server_id(run_id: str, role: str) -> str:
    return f"lr:{run_id}:{role}"


def _model(alias: ModelAlias, budget: int) -> TeamModelConfig:
    return TeamModelConfig(
        model_client_config=PrivateModelClientConfig(
            client_provider=alias.provider,
            api_base=alias.api_base,
            api_key=alias.api_key.get_secret_value(),
            timeout=100,
            stream_first_chunk_timeout=90,
            stream_idle_timeout=30,
        ),
        model_request_config=ModelRequestConfig(
            model=alias.model, temperature=alias.temperature, max_tokens=min(8192, budget)
        ),
    )


def _confirmation_factory(params: dict[str, Any], context: BuildContext) -> StrictConfirmInterruptRail:
    broker = context.extras.get("loanreview_confirmation")
    if context.member_name != "chief_reviewer" or not isinstance(broker, ConfirmationBroker):
        raise ValueError("确认轨道缺少主审运行上下文")
    return StrictConfirmInterruptRail(broker)


def member_agent_spec(card: RoleCard, settings: Settings, *, run_id: str) -> DeepAgentSpec:
    # S7 offline probe: SDK SkillTool requires sys_operation.fs(), which is
    # absent when file/shell capabilities are disabled. Use the specified
    # inline-method fallback; identities still come only from role cards.
    # Explicit empty Skill rail prevents implicit shared-library discovery.
    # Inline methods are the only Skill input; the guard hides SkillTool.
    from loanreview.harness.completion import register_completion

    register_completion()
    rails = [
        RailSpec(type="loanreview.task_completion", params={
            "max_rounds": card.max_iterations, "timeout_seconds": settings.case_timeout_s}),
        RailSpec(type="loanreview.role_guard"),
        InlineSkillSpec(),
    ]
    if card.role_type == "leader":
        rails.append(
            RailSpec(
                type="loanreview.confirm_interrupt",
                params={
                    "tool_names": [model_tool_name(tool) for tool in ASK_TOOLS],
                },
            )
        )
    if settings.compression_after_iteration:
        from loanreview.harness.inject import register_compression

        register_compression()
        rails.append(RailSpec(type="loanreview.compression_injection",
                              params={"iteration": settings.compression_after_iteration}))
    return DeepAgentSpec(
        model=_model(settings.main if card.model == "main" else settings.reader, settings.token_budget),
        mcps=[
            McpServerConfig(
                server_id=server_id(run_id, card.id),
                server_name=MCP_SERVER_NAME,
                server_path=settings.mcp_url(card.id),
                client_type="streamable-http",
            )
        ],
        rails=rails,
        enable_sys_operation=False,
        enable_read_image_multimodal=False,
        enable_skill_discovery=False,
        enable_async_subagent=False,
        enable_subagent_runtime=False,
        add_general_purpose_agent=False,
        enable_security_rail=True,
        enable_tool_resilience_rail=True,
        max_iterations=card.max_iterations,
        language="cn",
    )


def build_team_spec(
    case_key: str,
    settings: Settings,
    *,
    var_dir: Path,
    run_id: str | None = None,
    confirmation: ConfirmationBroker | None = None,
    control: RunControl | None = None,
    trajectory: Trajectory | None = None,
    evolution_rail: Any = None,
    experience_snapshot: Any = None,
) -> PrivateTeamSpec:
    from loanreview.harness.guard import register_guard

    run_id = run_id or uuid.uuid4().hex
    if confirmation is not None and (confirmation.run_id != run_id or confirmation.role != "chief_reviewer"):
        raise ValueError("确认凭据与本次主审运行不一致")
    broker = confirmation or ConfirmationBroker(run_id, "chief_reviewer")
    control = control or RunControl(settings.token_budget)
    register_guard()
    register_rail_provider("loanreview.confirm_interrupt", _confirmation_factory)
    cards = load_all()
    leader = cards["chief_reviewer"]
    agents = {card.id: member_agent_spec(card, settings, run_id=run_id) for card in cards.values()}
    if evolution_rail is not None:
        from loanreview.harness.evolution import register_evolution

        register_evolution()
        agents["chief_reviewer"].rails.append(RailSpec(type="loanreview.agent_approval_evolution"))

    def prompt_for(card: RoleCard) -> str:
        from loanreview.harness.evolution import experience_prompt

        base = build_team_prompt(card)
        return base + (experience_prompt(card.id, experience_snapshot) if experience_snapshot is not None else "")
    # Temporary verifiers get no role's HTTP capability or role Skill.
    fallback = DeepAgentSpec(
        model=_model(settings.main, settings.token_budget),
        mcps=[],
        rails=[
            RailSpec(type="loanreview.task_completion", params={
                "max_rounds": 20, "timeout_seconds": settings.case_timeout_s}),
            RailSpec(type="loanreview.role_guard"),
            InlineSkillSpec(),
        ],
        enable_sys_operation=False,
        enable_read_image_multimodal=False,
        enable_skill_discovery=False,
        enable_async_subagent=False,
        enable_subagent_runtime=False,
        add_general_purpose_agent=False,
        enable_security_rail=True,
        max_iterations=20,
        language="cn",
    )
    agents.update({"leader": fallback, "teammate": fallback.model_copy(deep=True)})
    identity = hashlib.sha256(f"{case_key}:{run_id}".encode()).hexdigest()[:24]
    return PrivateTeamSpec(
        team_name=f"lr_{identity}",
        lifecycle=TeamLifecycle.TEMPORARY,
        team_mode="predefined",
        dispatch_mode="scheduled",
        bootstrap_mode="framework",
        enable_member_messaging=True,
        enable_task_verification=True,
        default_max_review_rounds=2,
        enable_hitt=False,
        spawn_mode="inprocess",
        language="cn",
        evolution_enabled=False,
        storage=StorageSpec(type="sqlite", params={"connection_string": str(var_dir / "team.db")}),
        workspace=TeamWorkspaceConfig(enabled=False, version_control=False),
        build_context=BuildContext(
            extras={
                "loanreview_confirmation": broker,
                "loanreview_control": control,
                "loanreview_role_cards": cards,
                "loanreview_task_graph": load_task_graph(),
                "loanreview_trajectory": trajectory,
                "loanreview_agent_evolution": evolution_rail,
            }
        ),
        leader=LeaderSpec(
            member_name=leader.id,
            display_name=leader.display_name,
            desc=leader.desc,
            prompt=prompt_for(leader),
        ),
        predefined_members=[
            TeamMemberSpec(
                member_name=card.id,
                display_name=card.display_name,
                desc=card.desc,
                prompt=prompt_for(card),
                role_type=TeamRole.TEAMMATE,
            )
            for card in cards.values()
            if card.role_type == "teammate"
        ],
        agents=agents,
    )
