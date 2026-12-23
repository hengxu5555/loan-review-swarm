"""ORC-R4.1–4.2/S7: offline real SDK assembly and role-scoped Skill reads."""

from pathlib import Path

import httpx
import pytest

from loanreview.harness.settings import ModelAlias, Settings


@pytest.fixture
def settings(tmp_path):
    model = ModelAlias(provider="OpenAI", api_base="http://127.0.0.1:1/v1", api_key="private-offline-key", model="fake")
    return Settings(LR_MODEL_MAIN=model, LR_MODEL_READER=model, LR_HOME=tmp_path, OPENJIUWEN_HOME=tmp_path)


async def test_six_named_capabilities_and_real_skill_read_without_shell(settings, tmp_path, monkeypatch):
    from openjiuwen.agent_teams.agent.agent_configurator import AgentConfigurator
    from openjiuwen.agent_teams.paths import reset_task_openjiuwen_home, set_task_openjiuwen_home
    from openjiuwen.agent_teams.schema.team import TeamRole
    from openjiuwen.harness.rails.skills.skill_use_rail import SkillUseRail
    from openjiuwen.harness.tools.skills.skill_tool import SkillTool

    from loanreview.harness.confirmation import StrictConfirmInterruptRail
    from loanreview.harness.guard import RoleGuard
    from loanreview.harness.roles import ROLE_IDS, load_all
    from loanreview.harness.team_spec import build_team_spec

    async def reject(*args, **kwargs):
        raise AssertionError("offline spec construction cannot make HTTP requests")
    monkeypatch.setattr(httpx.AsyncClient, "send", reject)
    cards = load_all()
    home = set_task_openjiuwen_home(str(tmp_path))
    team = None
    try:
        spec = build_team_spec("case-private", settings, var_dir=tmp_path, run_id="first")
        other = build_team_spec("case-private", settings, var_dir=tmp_path, run_id="second")
        assert "private-offline-key" not in spec.model_dump_json()
        assert "private-offline-key" not in repr(spec)
        assert len(spec.predefined_members) == 5 and not spec.enable_hitt
        assert spec.bootstrap_mode == "framework" and spec.dispatch_mode == "scheduled"
        assert {spec.leader.member_name, *(member.member_name for member in spec.predefined_members)} == set(ROLE_IDS)
        assert spec.agents["leader"].mcps == spec.agents["teammate"].mcps == []
        assert {a.mcps[0].server_id for a in spec.agents.values() if a.mcps}.isdisjoint(
            {a.mcps[0].server_id for a in other.agents.values() if a.mcps})
        for role, card in cards.items():
            agent = AgentConfigurator.resolve_agent_spec(spec, TeamRole(card.role_type), role)
            assert agent is spec.agents[role]
            assert agent.mcps[0].server_path.endswith(f"/r/{role}/mcp")
            assert agent.mcps[0].server_name == "lr" and not agent.mcps[0].auth_headers
            assert not agent.enable_sys_operation and not agent.enable_subagent_runtime
            skill = next(rail for rail in agent.rails if rail.type == "core.skill_use")
            assert skill.params["skills_dir"] == [] and not skill.params["include_tools"]
            assert agent.model.model_client_config.stream_first_chunk_timeout == 90
        for fallback in ("leader", "teammate"):
            assert [r.type for r in spec.agents[fallback].rails if "skill" in r.type] == ["core.skill_use"]
        team = spec.build()
        assert len(team.harness.find_rails(StrictConfirmInterruptRail)) == 1
        assert len(team.harness.find_rails(RoleGuard)) == 1
        from loanreview.harness.completion import LedgerTaskCompletionRail
        assert len(team.harness.find_rails(LedgerTaskCompletionRail)) == 1
        assert team.harness.sys_operation is None
        manager = team.harness.get_deep_agent().ability_manager
        assert not {card.name for card in manager.list()} & {"bash", "read_file", "write_file", "execute_code"}
        from loanreview.harness.inline_skills import InlineOnlySkillRail
        skills = team.harness.find_rails(SkillUseRail)
        assert len(skills) == 1 and isinstance(skills[0], InlineOnlySkillRail)
        assert skills[0].skills_dir == []
        assert "主审编排细则" in spec.leader.prompt
        # Preserve S7's reproducible negative observation instead of claiming
        # native SkillTool works without its filesystem dependency.
        rail = SkillUseRail(skills_dir=[str(Path("skills").resolve())],
                            include_tools=False, enabled_skills=["lr-chief"])
        await rail.reload_skills()
        assert {skill.name for skill in rail.skills} == {"lr-chief"}
        tool = SkillTool(rail.sys_operation, lambda session=None: rail.skills)
        result = await tool.invoke({"skill_name": "lr-chief"})
        assert not result.success and "fs" in result.error
        denied = await tool.invoke({"skill_name": "lr-payment"})
        assert not denied.success
        traversal = await tool.invoke({"skill_name": "lr-chief", "relative_file_path": "../../.env"})
        assert not traversal.success
        for path in tmp_path.rglob("*"):
            if path.is_file():
                assert b"private-offline-key" not in path.read_bytes()
    finally:
        if team is not None:
            await team.harness.dispose()
        reset_task_openjiuwen_home(home)


async def test_transport_auth_does_not_reuse_another_role_or_run(settings):
    from openjiuwen.core.foundation.tool.auth.auth import ToolAuthConfig
    from openjiuwen.core.foundation.tool.auth.auth_callback import AuthType

    from loanreview.harness.roles import ROLE_IDS
    from loanreview.harness.team_spec import server_id
    from loanreview.harness.transport import RoleTransport

    tokens = {role: f"secret-{role}" for role in ROLE_IDS}
    runtime = RoleTransport("run-A", settings, tokens)
    for role in ROLE_IDS:
        cfg = ToolAuthConfig(auth_type=AuthType.HEADER_AND_QUERY, config={}, tool_type="lr",
                             tool_id=server_id("run-A", role))
        assert await runtime.auth(cfg) is not None
        cfg.tool_id = server_id("run-B", role)
        assert await runtime.auth(cfg) is None
    with pytest.raises(ValueError):
        RoleTransport("run", settings, dict.fromkeys(ROLE_IDS, "shared-secret"))
    await runtime.close()


async def test_inline_skill_guard_never_discovers_or_mounts_files(monkeypatch):
    from loanreview.harness.inline_skills import InlineOnlySkillRail
    rail = InlineOnlySkillRail()
    monkeypatch.setattr(rail, "_prepare_skills", lambda: pytest.fail("must not discover shared skills"))
    rail.init(None)
    await rail.before_invoke(None)
    await rail.before_model_call(None)
    await rail.after_invoke(None)
    with pytest.raises(PermissionError):
        rail.mount_skill_root("arbitrary")
