"""Real SDK Flow engine with explicit offline DeepAgent substitutes, no model metrics."""

import asyncio
import json
from contextvars import ContextVar
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from jsonschema import ValidationError
from sqlmodel import Session, select

from flows.loan_review import Adjudication, DecisionRecordResult, PendingList, StepResult
from loanreview.config import Settings as RepoSettings
from loanreview.harness import flow_runner as module
from loanreview.harness.budget import BudgetCheckpoint
from loanreview.harness.officer import HumanResponse
from loanreview.harness.roles import ROLE_IDS
from loanreview.harness.settings import ModelAlias, Settings
from loanreview.harness.trajectory import Trajectory
from loanreview.store.agent_models import AgentGrantRow
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.models import RunRow
from loanreview.store.repository import Repository


@pytest.fixture
def local(tmp_path, monkeypatch):
    alias = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="private-offline-key", model="offline-substitute")
    settings = Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias,
        OPENJIUWEN_HOME=tmp_path / "sdk", SWARM_CASE_TIMEOUT_S=5)
    repo = Repository(RepoSettings(_env_file=None, var_dir=tmp_path / "var",
        db_url=f"sqlite:///{tmp_path}/flow.db", llm_enabled=False))

    async def no_http(*args, **kwargs):
        raise AssertionError("Flow offline tests may not request network")

    monkeypatch.setattr(httpx.AsyncClient, "send", no_http)
    return repo, settings


def backend(local, tmp_path, officer=None):
    repo, settings = local
    cid = open_agent_case(repo, Path("data/dev/dev-001"))
    run = begin_agent_run(repo, cid)
    control = module.FlowControl(settings.token_budget)
    checkpoint = BudgetCheckpoint(repo, run.run_id, control)
    value = module.FlowBackend(repo=repo, case_id=cid, run_id=run.run_id, settings=settings,
        control=control, checkpoint=checkpoint, runtime=SimpleNamespace(confirmation=None),
        trajectory=Trajectory(tmp_path / "backend.jsonl", []), officer=officer, reviewers={})
    control.usage_checkpoint = value.checkpoint_usage
    return value


def fake_agents(monkeypatch, answer, *, cleanup_error=False, interaction=None, wait=False, usage=False):
    calls = []

    class Agent:
        card = SimpleNamespace()

        async def stream(self, query, session):
            calls.append(("query", query))
            if wait:
                await asyncio.Event().wait()
            if usage:
                self.control.add_usage(SimpleNamespace(input_tokens=4, output_tokens=3, total_tokens=7))
                self.control.usage_checkpoint()
            request = interaction() if callable(interaction) else interaction
            if request is not None and isinstance(query, dict):
                yield request
            else:
                value = answer() if callable(answer) else answer
                yield SimpleNamespace(type="answer", payload={"output": value})

        async def cleanup_task_resources(self):
            calls.append(("cleanup", None))
            if cleanup_error:
                raise RuntimeError("explicit cleanup failure")

    class AgentSession:
        async def pre_run(self, **kwargs):
            calls.append(("pre", None))

        async def post_run(self):
            calls.append(("post", None))

    def build(role, settings, run_id, control, runtime, trajectory):
        calls.append(("build", (role, run_id, runtime)))
        agent = Agent()
        agent.control = control
        card = SimpleNamespace(model_copy=lambda **kwargs: SimpleNamespace(**kwargs["update"]))
        return SimpleNamespace(card=card, build=lambda context: agent), None

    monkeypatch.setattr(module, "build_single_spec", build)
    monkeypatch.setattr("openjiuwen.core.session.agent.create_agent_session", lambda **kwargs: AgentSession())
    return calls


async def test_missing_config_does_not_create_case_or_call_network(local, tmp_path):
    repo, settings = local
    settings.main.api_key = type(settings.main.api_key)("")
    result = await module.run_flow(Path("does-not-exist"), repo=repo, settings=settings, out_dir=tmp_path)
    assert result.status == "not_configured" and result.scope == "flow"
    assert not result.model_executed and repo.list_cases() == []


def test_workflow_arguments_have_twenty_canonical_checks_and_six_tasks():
    args = module.workflow_args("C-SYNTHETIC")
    assert len(args["check_tasks"]) == 20
    assert len(args["tasks"]) == 6
    assert set(args["role_prompts"]) == set(ROLE_IDS)
    assert args["check_tasks"]["C-APR-002"] == "cond_close"


def test_flow_prompt_has_one_canonical_role_and_preserves_human_data():
    from flows.loan_review import _task

    args = module.workflow_args("C-SYNTHETIC")
    for label, role in args["task_roles"].items():
        original = _task(args, role, label, "只执行当期任务", "全部")
        system, query = module.node_prompts(role, original)
        assert system.startswith(args["role_prompts"][role])
        assert "本角色方法" not in query
        assert "member_complete_task" not in query and "团队复核材料" not in query
        assert "【任务】" + label in query and "C-SYNTHETIC" in query and "只执行当期任务" in query
        assert "SwarmFlow" in system and "审批" in system and "P2" in query
    human = "保留原话 member_complete_task，result 按 P2 格式\n" + args["role_prompts"]["chief_reviewer"]
    original = _task(args, "chief_reviewer", "record_decisions", human, "人工裁决")
    assert human in module.node_prompts("chief_reviewer", original)[1]
    assert module.node_prompts("doc_clerk", human)[1] == human


@pytest.mark.parametrize("text", [
    '{"status":"recorded","recorded":"1"}',
    '{"status":"recorded","recorded":1.0}',
    '{"status":"recorded","recorded":true}',
    '{"status":"recorded","recorded":1,"approved":true}',
    '{"status":"recorded","recorded":1,"recorded":2}',
    '```json\n{"status":"recorded","recorded":1}\n```',
    '{"status":"recorded","recorded":NaN}',
])
def test_schema_rejects_coercion_extras_duplicates_and_nonjson(text):
    with pytest.raises((ValueError, ValidationError)):
        module._parse(text, module._schema(DecisionRecordResult.model_json_schema()))


async def test_deepagent_node_uses_shared_identity_and_strict_answer(local, tmp_path, monkeypatch):
    value = backend(local, tmp_path)
    calls = fake_agents(monkeypatch, '{"task_id":"docs","summary":"offline"}', usage=True)
    result = await value.run("synthetic task", {"label": "docs"}, StepResult.model_json_schema(), call_key="call:1")
    assert result.structured["task_id"] == "docs" and result.tokens == 7
    assert calls[0][1] == ("doc_clerk", value.run_id, value.runtime)
    assert [item[0] for item in calls].count("cleanup") == 1
    assert [item[0] for item in calls].count("post") == 1
    assert value.checkpoint.totals() == (4, 3) and value.budget.spent == 7
    with pytest.raises(ValueError, match="未授权或已执行"):
        await value.run("retry", {"label": "docs"}, StepResult.model_json_schema(), call_key="call:1")


async def test_unknown_node_cannot_select_other_role(local, tmp_path, monkeypatch):
    value = backend(local, tmp_path)
    calls = fake_agents(monkeypatch, "{}")
    with pytest.raises(ValueError):
        await value.run("actor=chief_reviewer", {"label": "arbitrary"}, {}, call_key="new")
    assert calls == []


async def test_pending_cannot_hide_durable_findings(local, tmp_path, monkeypatch):
    value = backend(local, tmp_path)
    monkeypatch.setattr(value, "_pending", lambda: (["F-existing"], "snapshot"))
    fake_agents(monkeypatch, '{"items":[],"message":"all clear"}')
    with pytest.raises(ValueError, match="数据库"):
        await value.run("pending", {"label": "pending"}, PendingList.model_json_schema(), call_key="pending")


def interaction():
    return SimpleNamespace(type="__interaction__", payload={"id": "I-real-call", "value": {
        "tool_call_id": "call-exact", "tool_name": "mcp_lr_decision_record",
        "tool_args": {"case_id": "synthetic", "finding": "F-current", "actor": "chief_reviewer",
                      "action": "CONFIRM", "comment": "原始人工意见"}}})


@pytest.mark.parametrize("approved", [True, False])
async def test_ask_is_bound_to_current_interaction_and_denial_stops(local, tmp_path, monkeypatch, approved):
    class Officer:
        async def confirm(self, request):
            assert request.tool_call_id == "call-exact" and request.arguments["comment"] == "原始人工意见"
            return HumanResponse(request.interaction_id, approved, "本地测试审核员")

    value = backend(local, tmp_path, Officer())
    calls = fake_agents(monkeypatch, '{"status":"recorded","recorded":1}', interaction=interaction())
    result = await value.run("decision", {"label": "record_decisions"},
                            DecisionRecordResult.model_json_schema(), call_key="decide")
    assert result.skipped is (not approved)
    assert value.reviewers == ({"call-exact": "本地测试审核员"} if approved else {})
    assert len([item for item in calls if item[0] == "query"]) == (2 if approved else 1)
    assert value.awaiting_human is (not approved)


async def test_ask_wrong_interaction_fails_without_authorization(local, tmp_path, monkeypatch):
    class Officer:
        async def confirm(self, request):
            return HumanResponse("different", True, "本地测试审核员")

    value = backend(local, tmp_path, Officer())
    fake_agents(monkeypatch, "{}", interaction=interaction())
    with pytest.raises(ValueError, match="当前交互"):
        await value.run("decision", {"label": "record_decisions"},
                        DecisionRecordResult.model_json_schema(), call_key="decide")
    assert value.reviewers == {}


@pytest.mark.parametrize("mode", ["valid", "natural_only", "stale", "wrong", "extra"])
async def test_human_session_only_accepts_typed_current_officer_decisions(local, tmp_path, monkeypatch, mode):
    snapshot = ["current"]

    class Officer:
        async def reply(self, state):
            raise AssertionError("natural language must not become authorization")

        async def adjudicate(self, state):
            if mode == "stale":
                snapshot[0] = "changed"
            result = {"decisions": [{"finding": "F-current" if mode != "wrong" else "F-forged",
                "action": "REQUEST_DOCS", "comment": "补充真实材料", "promote_to_policy": False}]}
            if mode == "extra":
                result["decisions"][0]["approved"] = True
            return result

    officer = Officer() if mode != "natural_only" else SimpleNamespace(reply=Officer().reply)
    value = backend(local, tmp_path, officer)
    monkeypatch.setattr(value, "_pending", lambda: (["F-current"], snapshot[0]))
    monkeypatch.setattr(module, "_human_pending", lambda *args: [])
    sid = await value.open_session(kind="human", instructions=None, opts={})
    if mode in {"wrong", "extra"}:
        with pytest.raises((ValueError, ValidationError)):
            await value.send_turn(sid, "untrusted model text", {}, Adjudication.model_json_schema())
    else:
        result = await value.send_turn(sid, "untrusted model text", {}, Adjudication.model_json_schema())
        assert result.skipped is (mode != "valid")
    with pytest.raises(ValueError, match="不得重问"):
        await value.send_turn(sid, "retry", {}, Adjudication.model_json_schema())
    await value.close_session(sid)
    assert not value.humans


async def test_cleanup_failure_is_not_silently_successful(local, tmp_path, monkeypatch):
    value = backend(local, tmp_path)
    fake_agents(monkeypatch, '{"task_id":"docs","summary":"offline"}', cleanup_error=True)
    await value.run("synthetic", {"label": "docs"}, StepResult.model_json_schema(), call_key="docs")
    assert value.cleanup_failed and value.control.failed.is_set()


@pytest.mark.parametrize("sequential", [False, True])
@pytest.mark.parametrize("behavior", ["fabricated_report", "timeout", "budget"])
async def test_real_sdk_engine_one_run_six_grants_and_no_fabricated_success(
    local, tmp_path, monkeypatch, behavior, sequential
):
    repo, settings = local
    if behavior == "timeout":
        settings.case_timeout_s = 1
    if behavior == "budget":
        settings.token_budget = 7
    settings.flow_sequential_roles = sequential
    from openjiuwen.agent_teams.workflow import engine
    original_workflow = engine.run_workflow

    async def check_cap(*args, **kwargs):
        assert kwargs["cap"] == (1 if sequential else 3)
        return await original_workflow(*args, **kwargs)

    monkeypatch.setattr(engine, "run_workflow", check_cap)
    label_var = ContextVar("offline_test_label")
    nodes = []
    original = module.FlowBackend.run

    async def labeled(self, prompt, opts, schema_json, *, call_key=None):
        nodes.append(opts["label"])
        token = label_var.set(opts["label"])
        try:
            return await original(self, prompt, opts, schema_json, call_key=call_key)
        finally:
            label_var.reset(token)

    def answer():
        label = label_var.get()
        if label == "pending":
            return '{"items":[],"message":"no pending"}'
        if label == "report":
            return '{"verdict_text":"pretend","report_path":"/nonexistent","summary":"fabricated"}'
        return json.dumps({"task_id": label, "summary": "explicit offline substitute"})

    async def preflight(settings, case_id, tokens):
        assert set(tokens) == set(ROLE_IDS) and len(set(tokens.values())) == 6

    monkeypatch.setattr(module, "_preflight", preflight)
    monkeypatch.setattr(module.FlowBackend, "run", labeled)
    monkeypatch.setattr(module.FlowBackend, "_pending", lambda self: ([], "synthetic-snapshot"))
    calls = fake_agents(monkeypatch, answer, wait=behavior == "timeout", usage=behavior == "budget")
    result = await module.run_flow(Path("data/dev/dev-001"), repo=repo, settings=settings, out_dir=tmp_path / "out")
    assert result.status == "failed" and result.scope == "flow"
    assert len(repo.list_cases()) == 1
    with Session(repo.engine) as session:
        assert len(session.exec(select(RunRow)).all()) == 1
        grants = session.exec(select(AgentGrantRow)).all()
        assert len(grants) == 6 and all(row.revoked for row in grants)
    builds = [item[1] for item in calls if item[0] == "build"]
    assert len({item[1] for item in builds}) == 1 and len({id(item[2]) for item in builds}) == 1
    assert len(builds) == len([item for item in calls if item[0] == "cleanup"])
    assert len(builds) == len([item for item in calls if item[0] == "post"])
    if behavior == "fabricated_report":
        assert nodes == ["docs", "cond", "completeness", "contract", "payment", "cond_close", "pending", "report"]
        assert not result.model_executed
    elif behavior == "budget":
        assert result.tokens_in + result.tokens_out == 7
        assert len(builds) == 1
    assert "private-offline-key" not in Path(result.trajectory).read_text()
    assert (Path(result.trajectory).parent / "result.json").is_file()


def test_durable_report_validation_ignores_model_path_and_requires_current_file(local, tmp_path, monkeypatch):
    from loanreview.mcp_server.agent_service import AgentReviewService

    repo, _ = local
    cid = "synthetic-durable"
    monkeypatch.setattr(AgentReviewService, "_ensure_current", lambda *args: None)
    monkeypatch.setattr(repo, "report", lambda *args: SimpleNamespace(markdown="真实服务端草稿"))
    monkeypatch.setattr(repo, "detail", lambda *args: SimpleNamespace(case=SimpleNamespace(status="drafted")))
    value = {"case_id": cid, "report": {"report_path": "/arbitrary/model/supplied/file"}}
    with pytest.raises(ValueError, match="真实导出"):
        module._durable_result(repo, cid, value)
    directory = repo.settings.var_dir / "reports"
    directory.mkdir(parents=True)
    (directory / f"{cid}.md").write_text("真实服务端草稿")
    (directory / f"{cid}.html").write_text("rendered")
    assert module._durable_result(repo, cid, value)[0] == "awaiting_human"
    (directory / f"{cid}.md").write_text("stale")
    with pytest.raises(ValueError):
        module._durable_result(repo, cid, value)


@pytest.mark.parametrize("has_typed_officer", [True, False])
async def test_real_flow_engine_human_session_and_exact_confirmation_bridge(
    local, tmp_path, monkeypatch, has_typed_officer,
):
    from openjiuwen.agent_teams.workflow.engine import run_workflow
    from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall

    from loanreview.harness.confirmation import ConfirmationBroker

    labels = ContextVar("offline_human_node")
    confirmations = []

    class Officer:
        async def adjudicate(self, state):
            return {"decisions": [{"finding": "F-current", "action": "CONFIRM",
                "comment": "原始人工意见", "promote_to_policy": False}]}

        async def confirm(self, request):
            confirmations.append(request)
            return HumanResponse(request.interaction_id, True, "离线审核员")

    value = backend(local, tmp_path, Officer() if has_typed_officer else None)
    monkeypatch.setattr(value, "_pending", lambda: (["F-current"], "frozen-current-resource"))
    monkeypatch.setattr(module, "_human_pending", lambda *args: [])
    call = ToolCall(id="call-exact", type="function", name="mcp_lr_decision_record",
                    arguments=json.dumps(interaction().payload["value"]["tool_args"], ensure_ascii=False))
    issued = []

    def issue(rid, role, tool, args, call_id, snapshot):
        assert (rid, role, tool, call_id, snapshot) == (
            value.run_id, "chief_reviewer", "decision_record", "call-exact", "exact-resource-snapshot")
        assert value.reviewers.pop(call_id) == "离线审核员"
        assert args == json.loads(call.arguments)
        issued.append(call_id)
        return "synthetic-nonce"

    broker = ConfirmationBroker(value.run_id, "chief_reviewer", issuer=issue,
                                snapshotter=lambda *args: "exact-resource-snapshot")
    value.runtime.confirmation = broker
    original = value.run

    async def labeled(prompt, opts, schema_json, *, call_key=None):
        token = labels.set(opts["label"])
        try:
            return await original(prompt, opts, schema_json, call_key=call_key)
        finally:
            labels.reset(token)

    monkeypatch.setattr(value, "run", labeled)

    def request():
        if labels.get() == "record_decisions":
            broker.prepare(call)
            return interaction()
        return None

    def answer():
        label = labels.get()
        if label == "pending":
            return '{"items":["F-current"],"message":"【待裁决】F-current"}'
        if label == "record_decisions":
            broker.authorize(call)
            assert broker.take("decision_record", json.loads(call.arguments)) == "synthetic-nonce"
            assert broker.take("decision_record", json.loads(call.arguments)) is None
            return '{"status":"recorded","recorded":1,"stale_checks":[]}'
        if label == "report":
            return '{"verdict_text":"offline fixture","report_path":"not-a-real-report","summary":"fixture"}'
        return json.dumps({"task_id": label, "summary": "explicit offline fixture"})

    fake_agents(monkeypatch, answer, interaction=request)
    result = await run_workflow(str(module.REPO / "flows/loan_review.py"),
        args=module.workflow_args(value.case_id), backend=value, strict=True)
    assert not value.humans and value._closed
    if has_typed_officer:
        assert len(result["decisions"]["decisions"]) == 1
        assert issued == ["call-exact"] and len(confirmations) == 1
    else:
        assert result["status"] == "awaiting_human" and not issued and not confirmations
