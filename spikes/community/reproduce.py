"""Standalone openjiuwen==0.1.22 issue probes. No project imports or model calls."""

from __future__ import annotations

import argparse
import asyncio
import importlib.abc
import importlib.metadata
import importlib.util
import json
import socket
import sys
import tempfile
from pathlib import Path
from typing import Any


class CodecOverride(importlib.abc.MetaPathFinder):
    """Use one explicitly selected review candidate, without changing site-packages."""

    def __init__(self, path: Path):
        self.path = path.resolve()

    def find_spec(self, fullname: str, path: Any = None, target: Any = None) -> Any:
        if fullname == "openjiuwen.extensions.observability.otlp_codec":
            return importlib.util.spec_from_file_location(fullname, self.path)
        return None


def distribution(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def deny_network(*args: Any, **kwargs: Any) -> None:
    raise RuntimeError("Community probe forbids network")


async def skill() -> dict[str, Any]:
    from openjiuwen.harness.rails.skills.skill_use_rail import SkillUseRail
    from openjiuwen.harness.tools.skills.skill_tool import SkillTool

    with tempfile.TemporaryDirectory(prefix="sdk-readonly-skill-") as folder:
        path = Path(folder) / "synthetic-skill"
        path.mkdir()
        (path / "SKILL.md").write_text("---\nname: synthetic-skill\ndescription: synthetic\n---\nRead-only method.\n")
        rail = SkillUseRail(skills_dir=[folder], include_tools=False, enabled_skills=["synthetic-skill"])
        await rail.reload_skills()
        result = await SkillTool(rail.sys_operation, lambda session=None: rail.skills).invoke(
            {"skill_name": "synthetic-skill"}
        )
        return {"discovered": [item.name for item in rail.skills], "operation_is_none": rail.sys_operation is None,
                "success": result.success, "error": result.error}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["skill", "team-import"])
    parser.add_argument("--codec", type=Path, help="Explicit review candidate; never written to the SDK")
    args = parser.parse_args()
    socket.socket.connect = deny_network  # type: ignore[method-assign]
    socket.create_connection = deny_network  # type: ignore[assignment]
    if args.codec:
        sys.meta_path.insert(0, CodecOverride(args.codec))
    report: dict[str, Any] = {
        "sdk_distribution": distribution("openjiuwen"), "model_calls": 0, "network_allowed": False,
        "exporters": {name: distribution(name) for name in (
            "opentelemetry-exporter-otlp", "opentelemetry-exporter-otlp-proto-http",
            "opentelemetry-exporter-otlp-proto-grpc",
        )},
    }
    try:
        import openjiuwen

        report["sdk_source"] = openjiuwen.__file__
        if args.mode == "skill":
            report["result"] = asyncio.run(skill())
        else:
            from openjiuwen.agent_teams import TeamAgentSpec

            report["result"] = {"imported": TeamAgentSpec.__name__}
            if args.codec:
                from openjiuwen.extensions.observability.otlp_codec import _encode_spans

                try:
                    _encode_spans([])
                except ModuleNotFoundError as exc:
                    report["encoding_without_exporter"] = str(exc)
        report["status"] = "observed"
    except Exception as exc:
        report.update(status="error", error_type=type(exc).__name__, error=str(exc))
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "observed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
