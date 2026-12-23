"""Candidate-module tests against SDK 0.1.22 dependencies, not an entire develop checkout."""

import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

CANDIDATES = Path(os.environ.get("LR_CANDIDATE_ROOT", "var/community-20261207/candidate"))


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, CANDIDATES / path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


@pytest.fixture
def skill_module():
    return module("openjiuwen/harness/tools/skills/skill_tool.py", "community_skill_candidate")


async def test_snapshot_needs_no_file_reads_and_copies_host_mapping(skill_module, monkeypatch, tmp_path):
    from openjiuwen.core.single_agent.skills.skill_manager import Skill

    skill = Skill(name="approved", description="synthetic", directory=tmp_path / "absent")
    snapshots = {"approved": "Read-only approved method."}
    tool = skill_module.SkillTool(None, lambda: [skill], readonly_skill_contents=snapshots)
    snapshots["approved"] = "changed later"

    def forbidden(*args, **kwargs):
        raise AssertionError("Read-only snapshots must not walk or read the filesystem")

    monkeypatch.setattr(skill_module, "_skill_layout_metadata", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    result = await tool.invoke({"skill_name": "approved"})
    assert result.success and result.data["skill_content"] == "Read-only approved method."


@pytest.mark.parametrize("path", ["../outside", "/tmp/outside", "references/private.md", "scripts/run.py"])
async def test_snapshot_cannot_read_arbitrary_files(skill_module, tmp_path, path):
    from openjiuwen.core.single_agent.skills.skill_manager import Skill

    skill = Skill(name="approved", description="synthetic", directory=tmp_path)
    tool = skill_module.SkillTool(None, lambda: [skill], readonly_skill_contents={"approved": "allowed"})
    assert not (await tool.invoke({"skill_name": "approved", "relative_file_path": path})).success


async def test_snapshot_requires_explicit_host_content_and_current_enabled_skill(skill_module, tmp_path):
    from openjiuwen.core.single_agent.skills.skill_manager import Skill

    skill = Skill(name="approved", description="synthetic", directory=tmp_path)
    enabled = [skill]
    disabled = skill_module.SkillTool(None, lambda: enabled)
    assert not (await disabled.invoke({"skill_name": "approved"})).success
    tool = skill_module.SkillTool(None, lambda: enabled, readonly_skill_contents={"approved": "allowed"})
    assert not (await tool.invoke({"skill_name": "unknown"})).success
    enabled.clear()
    assert not (await tool.invoke({"skill_name": "approved"})).success


async def test_bound_operation_keeps_existing_backend_path(skill_module, tmp_path):
    from openjiuwen.core.single_agent.skills.skill_manager import Skill

    skill = Skill(name="approved", description="synthetic", directory=tmp_path)
    read = AsyncMock(return_value=SimpleNamespace(code=0, data=SimpleNamespace(content="backend content")))
    operation = SimpleNamespace(fs=lambda: SimpleNamespace(read_file=read))
    tool = skill_module.SkillTool(operation, lambda: [skill], readonly_skill_contents={"approved": "ignored"})
    result = await tool.invoke({"skill_name": "approved"})
    assert result.success and result.data["skill_content"] == "backend content"
    read.assert_awaited_once_with(str(tmp_path / "SKILL.md"))


def test_lazy_codec_preserves_both_wire_formats_with_exporter_installed():
    from openjiuwen.extensions.observability import otlp_codec as original
    from opentelemetry.sdk.trace import ReadableSpan
    from opentelemetry.trace import SpanContext, TraceFlags

    candidate = module("openjiuwen/extensions/observability/otlp_codec.py", "community_codec_candidate")
    span = ReadableSpan(name="synthetic", context=SpanContext(1, 2, False, TraceFlags(1)),
                        start_time=1, end_time=2, attributes={"case": "synthetic"})
    for name in ("encode_span_to_otlp_json", "encode_span_with_addressed_sequences"):
        before, after = getattr(original, name)(span), getattr(candidate, name)(span)
        if isinstance(before, tuple):
            assert json.loads(before[0]) == json.loads(after[0]) and before[1] == after[1]
        else:
            assert json.loads(before) == json.loads(after)
