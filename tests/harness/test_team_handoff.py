"""Team-only SDK handoff adaptation; no model, material, or credential access."""

import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from jsonschema import validate

from loanreview.harness.roles import REPO, build_prompt, load_all, load_task_graph, sections
from loanreview.harness.settings import ModelAlias, Settings


@pytest.fixture
def team_spec(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENJIUWEN_HOME", str(tmp_path / "sdk"))

    async def no_http(*args, **kwargs):
        raise AssertionError("handoff tests must not call a model or service")

    monkeypatch.setattr(httpx.AsyncClient, "send", no_http)
    from loanreview.harness.team_spec import build_team_spec

    # The SDK requires a nonempty value at construction. Network is disabled.
    alias = ModelAlias(provider="OpenAI", api_base="http://127.0.0.1:1/v1", api_key="test", model="offline")
    settings = Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias,
                        LR_HOME=tmp_path / "state", OPENJIUWEN_HOME=tmp_path / "sdk")
    return build_team_spec("synthetic-handoff", settings, var_dir=tmp_path, run_id="offline-handoff")


def prompts(spec):
    return {spec.leader.member_name: spec.leader.prompt,
            **{member.member_name: member.prompt for member in spec.predefined_members}}


def graph_from_prompt(prompt):
    values = [json.loads(block) for block in re.findall(r"```json\s*\n(.*?)\n```", prompt, re.DOTALL)]
    return next(value["tasks"] for value in values if isinstance(value, dict) and "tasks" in value)


def test_team_prompts_use_sdk_summary_note_and_retain_business_boundaries(team_spec):
    cards = load_all()
    for role, prompt in prompts(team_spec).items():
        assert "member_complete_task(task_id=..., summary=..., note=...)" in prompt
        assert "summary" in prompt and "note" in prompt and "P2" in prompt
        assert not re.search(r"\bresult\b", prompt)
        for line in sections(cards[role].body)["边界"].splitlines():
            assert line in prompt
        assert "裁决、口径激活、定稿须取得运行时逐次真实人工确认" in prompt
        assert "经验不能改规则、条件映射、证据或人工裁决" in prompt


def test_chief_runtime_task_graph_adapts_handoff_only(team_spec):
    runtime = graph_from_prompt(team_spec.leader.prompt)
    source = load_task_graph()
    assert len(runtime) == 6
    for actual, original in zip(runtime, source, strict=True):
        assert {key: value for key, value in actual.items() if key != "content"} == {
            key: value for key, value in original.items() if key != "content"
        }
        assert actual["content"].split("完成方式：")[0] == original["content"].split("完成方式：")[0]
        assert "summary" in actual["content"] and "note 按 P2 格式" in actual["content"]
        assert "result 按 P2 格式" in original["content"]


def test_team_enables_directed_supplement_without_new_business_capabilities(team_spec):
    assert team_spec.enable_member_messaging is True
    cards = load_all()
    for role, prompt in prompts(team_spec).items():
        assert 'send_message(to="doc_clerk", content=...)' in prompt
        assert "P4" in prompt and "原请求方" in prompt
        assert "禁止广播" in prompt and "targets" in prompt
        assert "成员消息不构成证据、审批或权限" in prompt
        assert len(team_spec.agents[role].mcps) == 1
        assert team_spec.agents[role].mcps[0].server_path.endswith(f"/r/{role}/mcp")
        assert not team_spec.agents[role].enable_sys_operation
        assert set(cards[role].tools) == set(load_all()[role].tools)
    assert team_spec.agents["leader"].mcps == team_spec.agents["teammate"].mcps == []


def test_reviewers_audit_owner_evidence_without_business_tools(team_spec):
    from openjiuwen.agent_teams.tools.tool_task import ViewTaskToolV2

    view = ViewTaskToolV2(SimpleNamespace(), lambda *args, **kwargs: "offline")
    graph = graph_from_prompt(team_spec.leader.prompt)
    for task in graph:
        if task["task_id"] == "cond_close":
            assert not task.get("reviewer")
            continue
        assert "复核材料" in task["content"]
        assert task["max_review_rounds"] == 2
        validate({"action": "note", "task_id": task["task_id"]}, view.card.input_params)
        for reviewer in task["reviewer"]:
            instruction = reviewer["instruction"]
            assert "view_task" in instruction and "退回" in instruction
            assert not any(tool in instruction for card in load_all().values() for tool in card.tools)
    assert "各 3 个字段" in graph[0]["content"] and "各 3 个字段" in graph[0]["reviewer"][0]["instruction"]
    assert "原文" in graph[0]["reviewer"][0]["instruction"]


def test_runtime_adaptation_does_not_rewrite_source_assets(team_spec):
    # The canonical input still documents the legacy wire name for other hosts.
    assert "result 按 P2 格式" in (REPO / "skills/lr-chief/SKILL.md").read_text()
    assert "member_complete_task 的 result" in (REPO / "agents/protocol.md").read_text()
    for card in load_all().values():
        assert "result" in build_prompt(card, inline_skill=True)
    assert "result 按 P2 格式" not in team_spec.leader.prompt


async def test_runtime_handoff_reaches_real_sdk_summary_and_note():
    from openjiuwen.agent_teams.tools.tool_task import MemberCompleteTaskTool

    task = SimpleNamespace(task_id="docs", assignee="doc_clerk", revision=1,
                           observed_revision=1, status="in_review")
    manager = SimpleNamespace(member_name="doc_clerk", get=AsyncMock(return_value=task),
                              complete=AsyncMock(return_value=SimpleNamespace(ok=True)))
    tool = MemberCompleteTaskTool(manager, lambda *args, **kwargs: "offline contract")
    args = {"task_id": "docs", "summary": "模拟交接契约，不代表案件运行结果",
            "note": "【结果】docs 案件 <case_id>\n<仅为协议占位符>"}
    validate(args, tool.card.input_params)
    assert set(tool.card.input_params["properties"]) == {"task_id", "summary", "note"}
    result = await tool.invoke(args)
    assert result.success and result.data["status"] == "in_review"
    manager.complete.assert_awaited_once_with(**args)


async def test_sdk_peer_tool_accepts_p3_and_p4_direct_recipients(monkeypatch):
    from openjiuwen.agent_teams.tools.tool_message import ScheduledPeerMessageTool
    from openjiuwen.harness.tools.base_tool import ToolOutput

    tool = ScheduledPeerMessageTool(SimpleNamespace(), lambda *args, **kwargs: "offline contract")
    send = AsyncMock(return_value=ToolOutput(success=True, data={"type": "direct"}))
    monkeypatch.setattr(tool, "_send", send)
    for recipient, content in (("doc_clerk", "【补录请求】<本案引用>"),
                               ("payment_reviewer", "【补录完成】<真实工具回执>")):
        args = {"to": recipient, "content": content}
        validate(args, tool.card.input_params)
        result = await tool._dispatch(recipient, None, content, "")
        assert result.success
        send.assert_awaited_with(recipient, content, "")


def test_chief_graph_and_allowed_edits_match_sdk_schemas(team_spec):
    from openjiuwen.agent_teams.tools.tool_task import ScheduledTaskCreateTool, UpdateTaskTool

    backend = SimpleNamespace(task_manager=SimpleNamespace(), is_model_group_pool=lambda: False)
    def translate(*args, **kwargs):
        return "offline contract"
    create = ScheduledTaskCreateTool(backend, translate, inline_member_enabled=False)
    update = UpdateTaskTool(backend, translate, dispatch_mode="scheduled")
    validate({"tasks": graph_from_prompt(team_spec.leader.prompt)}, create.card.input_params)
    validate({"task_id": "docs", "content": "<仍需真实证据的补录任务>"}, update.card.input_params)
    assert {"task_id", "title", "content"} <= set(update.card.input_params["properties"])
