"""Pinned openJiuwen assembly: named members own separate MCP server identities."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from openjiuwen.agent_teams import (
    LeaderSpec,
    StorageSpec,
    TeamAgentSpec,
    TeamLifecycle,
    TeamMemberSpec,
    TeamRole,
)
from openjiuwen.agent_teams.schema.build_context import BuildContext
from openjiuwen.agent_teams.schema.deep_agent_spec import DeepAgentSpec, RailSpec, TeamModelConfig
from openjiuwen.agent_teams.team_workspace.models import TeamWorkspaceConfig
from openjiuwen.core.foundation.llm import ModelClientConfig, ModelRequestConfig
from openjiuwen.core.foundation.tool import McpServerConfig
from pydantic import Field, SerializerFunctionWrapHandler, model_serializer

from loanreview.swarm.control import HUMAN, LEADER, MEMBERS, RunControl

PROMPTS = Path(__file__).parent / "prompts"
TEAMMATES = {
    "condition_analyst": ("批复条件解析员", "拆解批复条件并执行 G1 检查"),
    "completeness_reviewer": ("材料齐全审查员", "核对 G2 材料齐全有效"),
    "contract_reviewer": ("合同一致性审查员", "核对 G3 合同、签章与 C-DATE-002"),
    "payment_reviewer": ("用途与受托支付审查员", "核对 G4 支付与 C-DATE-001"),
}
ROLE_SKILLS = {
    LEADER: "lr-chief", "condition_analyst": "lr-conditions", "completeness_reviewer": "lr-completeness",
    "contract_reviewer": "lr-contract", "payment_reviewer": "lr-payment",
}


def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")


def role_prompt(name: str, snapshot: dict[str, Any] | None = None) -> str:
    path = Path(__file__).resolve().parents[3] / "legacy" / "skills-17-tools" / ROLE_SKILLS[name] / "SKILL.md"
    skill = "\n\n" + path.read_text(encoding="utf-8") if path.is_file() else ""
    items = [item for item in (snapshot or {}).get("items", [])
             if item.get("skill_id") == ROLE_SKILLS[name] and item.get("status") == "active"]
    experience = ""
    if items:
        frozen = {key: (snapshot or {}).get(key) for key in ("run_id", "content_hash")}
        frozen["items"] = items
        experience = "\n\n" + prompt("_approved_experience") + "\n" + json.dumps(frozen, ensure_ascii=False)
    return prompt(name) + skill + experience


class PrivateModelClientConfig(ModelClientConfig):
    api_key: str = Field(default="", exclude=True, repr=False)


class PrivateTeamSpec(TeamAgentSpec):
    @model_serializer(mode="wrap")
    def serialize_without_credentials(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # SDK snapshots serialize the entire spec. Nested base-class schemas do
        # not honor a subclass field's exclude flag, so strip here too.
        data: dict[str, Any] = handler(self)
        for agent in data.get("agents", {}).values():
            model = agent.get("model")
            if isinstance(model, dict):
                model.get("model_client_config", {}).pop("api_key", None)
        return data


def server_id(run_id: str, member: str) -> str:
    return f"loanreview:{run_id}:{member}"


def build_team_spec(
    *, case_id: str, run_id: str, api_base: str, api_key: str, model_name: str,
    mcp_url: str, var_dir: Path, control: RunControl, provider: str = "OpenAI", evolution_rail: Any = None,
) -> TeamAgentSpec:
    from loanreview.swarm.rails import register_guard

    register_guard()
    if evolution_rail is not None:
        from loanreview.swarm.evolution import register_evolution

        register_evolution()
    model = TeamModelConfig(
        model_client_config=PrivateModelClientConfig(
            client_provider=provider, api_key=api_key, api_base=api_base,
            timeout=60, stream_first_chunk_timeout=45, stream_idle_timeout=30,
        ),
        model_request_config=ModelRequestConfig(model=model_name, temperature=0.1),
    )

    def agent(member: str | None = None) -> DeepAgentSpec:
        return DeepAgentSpec(
            model=model,
            mcps=[] if member is None else [McpServerConfig(
                server_id=server_id(run_id, member), server_name="loan-review", server_path=mcp_url,
                client_type="streamable-http",
            )],
            rails=[RailSpec(type="loanreview.run_guard")] + (
                [RailSpec(type="loanreview.approval_evolution")] if member == LEADER and evolution_rail else []),
            enable_sys_operation=False, enable_skill_discovery=False, enable_read_image_multimodal=False,
            enable_async_subagent=False, enable_subagent_runtime=False, add_general_purpose_agent=False,
            enable_security_rail=True, enable_tool_resilience_rail=True,
            max_iterations=60 if member == LEADER else 30, language="cn",
        )

    members = [TeamMemberSpec(
        member_name=name, display_name=display, desc=desc,
        prompt=role_prompt(name, control.skill_snapshot) + "\n\n" + prompt("_member_common"),
        role_type=TeamRole.TEAMMATE,
    ) for name, (display, desc) in TEAMMATES.items()]
    members.append(TeamMemberSpec(
        member_name=HUMAN, display_name="放款审核员", desc="在工作台做最终裁决的真人审核员",
        role_type=TeamRole.PASSIVE_HUMAN,
    ))
    # Temporary reviewers inherit only a role fallback. Evidence travels in
    # the deliverable; reviewers cannot inherit a named member's MCP token.
    agents = {"leader": agent(), "teammate": agent()}
    agents.update({member: agent(member) for member in MEMBERS})
    name = hashlib.sha256(f"{case_id}:{run_id}".encode()).hexdigest()[:24]
    return PrivateTeamSpec(
        team_name=f"lr_{name}", lifecycle=TeamLifecycle.TEMPORARY,
        team_mode="predefined", dispatch_mode="scheduled", enable_task_verification=True,
        default_max_review_rounds=2, enable_hitt=True, expose_human_agents_to_teammates=False,
        spawn_mode="inprocess", evolution_enabled=False, language="cn",
        storage=StorageSpec(type="sqlite", params={"connection_string": str(var_dir / "team.db")}),
        workspace=TeamWorkspaceConfig(enabled=False, version_control=False),
        build_context=BuildContext(extras={"loanreview_control": control, "loanreview_evolution": evolution_rail}),
        leader=LeaderSpec(member_name=LEADER, display_name="主审", desc="编排、汇总、人工升级与摘要",
                          prompt=role_prompt(LEADER, control.skill_snapshot)),
        predefined_members=members, agents=agents,
    )
