"""FIN-T11/12 reproducible SDK-only probes, with network access forbidden."""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import socket
import tempfile
import traceback
from pathlib import Path
from typing import Any


def deny_network(*args: Any, **kwargs: Any) -> None:
    raise RuntimeError("SDK upgrade probe forbids network access")


def installed(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


async def skill_probe(root: Path) -> dict[str, Any]:
    from openjiuwen.harness.rails.skills.skill_use_rail import SkillUseRail
    from openjiuwen.harness.tools.skills.skill_tool import SkillTool

    skill_dir = root / "probe-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(
        "---\nname: probe-skill\ndescription: Offline SDK upgrade probe\n---\nRead-only method.\n"
    )
    rail = SkillUseRail(skills_dir=[str(root)], include_tools=False, enabled_skills=["probe-skill"])
    await rail.reload_skills()
    tool = SkillTool(rail.sys_operation, lambda session=None: rail.skills)
    result = await tool.invoke({"skill_name": "probe-skill"})
    return {
        "discovered": [skill.name for skill in rail.skills],
        "filesystem_enabled": rail.sys_operation is not None,
        "load_success": result.success,
        "error": result.error,
    }


async def build_probe(root: Path) -> dict[str, Any]:
    from openjiuwen.agent_teams import LeaderSpec, StorageSpec, TeamAgentSpec, TeamLifecycle, TeamMemberSpec
    from openjiuwen.agent_teams.paths import reset_task_openjiuwen_home, set_task_openjiuwen_home
    from openjiuwen.agent_teams.team_workspace.models import TeamWorkspaceConfig
    from openjiuwen.core.foundation.llm import ModelClientConfig, ModelRequestConfig
    from openjiuwen.harness.schema.deep_agent_spec import DeepAgentSpec, RailSpec, TeamModelConfig

    context = set_task_openjiuwen_home(str(root))
    team = None
    try:
        agent = DeepAgentSpec(
            model=TeamModelConfig(
                model_client_config=ModelClientConfig(
                    client_provider="OpenAI", api_base="http://127.0.0.1:1/v1", api_key="offline-probe-only"
                ),
                model_request_config=ModelRequestConfig(model="offline-probe"),
            ),
            rails=[RailSpec(type="core.skill_use", params={"skills_dir": [], "include_tools": False})],
            enable_sys_operation=False,
            enable_skill_discovery=False,
            enable_async_subagent=False,
            enable_subagent_runtime=False,
            add_general_purpose_agent=False,
            enable_read_image_multimodal=False,
        )
        spec = TeamAgentSpec(
            team_name="offline_upgrade_probe",
            lifecycle=TeamLifecycle.TEMPORARY,
            storage=StorageSpec(type="sqlite", params={"connection_string": str(root / "team.db")}),
            workspace=TeamWorkspaceConfig(enabled=False, version_control=False),
            leader=LeaderSpec(member_name="probe_leader", prompt="Offline probe"),
            predefined_members=[
                TeamMemberSpec(member_name="probe_member", display_name="Probe member", prompt="Offline member")
            ],
            agents={"leader": agent, "teammate": agent.model_copy(deep=True)},
            enable_hitt=False,
            evolution_enabled=False,
        )
        team = spec.build()
        return {"built": True, "filesystem_enabled": team.harness.sys_operation is not None}
    finally:
        if team is not None:
            await team.harness.dispose()
        reset_task_openjiuwen_home(context)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["skill", "build"])
    args = parser.parse_args()
    # No application configuration or environment credentials are accessed.
    socket.socket.connect = deny_network  # type: ignore[method-assign]
    socket.create_connection = deny_network  # type: ignore[assignment]
    report: dict[str, Any] = {
        "mode": args.mode,
        "sdk_version": installed("openjiuwen"),
        "exporters": {
            name: installed(name)
            for name in (
                "opentelemetry-exporter-otlp",
                "opentelemetry-exporter-otlp-proto-http",
                "opentelemetry-exporter-otlp-proto-grpc",
            )
        },
        "network_allowed": False,
        "model_calls": 0,
    }
    try:
        with tempfile.TemporaryDirectory(prefix="lr-sdk-probe-") as folder:
            report["result"] = asyncio.run((skill_probe if args.mode == "skill" else build_probe)(Path(folder)))
        report["status"] = "observed"
    except Exception as exc:
        report.update(status="error", error_type=type(exc).__name__, error=str(exc), traceback=traceback.format_exc())
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "observed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
