"""Real SDK Flow engine + DeepAgent object + child MCP; explicitly scripted model.

Reads synthetic PDF pages through real tools, never facts_truth/ground_truth.
This is wiring evidence only, not model accuracy or extraction benchmarking.
"""
import json
import re
from pathlib import Path

from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall
from openjiuwen.core.runner import Runner
from sqlmodel import Session, select

from loanreview.harness.mcp_proc import McpProcess
from loanreview.harness.officer import HumanResponse
from loanreview.harness.single_context import SingleContextBackend, run_single_context
from loanreview.schemas.tool_io import TOOL_INPUTS
from loanreview.store.agent_models import AgentGrantRow, ToolConfirmationRow
from loanreview.store.models import DecisionRow
from scripts.agent_service_smoke import TITLES, form, page_lines
from tests.harness.test_single_context import setup


async def test_one_agent_real_mcp_documents_checks_human_resume_and_draft(tmp_path, monkeypatch):
    repo, settings = setup(tmp_path)
    settings.case_timeout_s = 90
    backends, stages, identities, calls, answers, outstanding = [], [], [], [], [], []
    observed = []
    original = SingleContextBackend._agent

    class Officer:
        async def adjudicate(self, state):
            answers[:] = [{"finding": "F" + f["finding_id"][:8], "action": "OVERRIDE_FAIL",
                          "comment": "显式离线审核员逐项拒绝", "promote_to_policy": False}
                         for f in state["pending"]]
            return {"decisions": [dict(item) for item in answers]}

        async def confirm(self, request):
            assert request.arguments["comment"] == "显式离线审核员逐项拒绝"
            return HumanResponse(request.interaction_id, True, "离线审核员")

    async def install(self):
        await original(self)
        if self in backends:
            return
        backends.append(self)
        real_stream = self.agent.stream
        from openjiuwen.core.foundation.llm.schema.message import UsageMetadata
        from openjiuwen.core.foundation.llm.schema.message_chunk import AssistantMessageChunk

        class OfflineDecisionProvider:
            async def stream(provider, **kwargs):
                if answers:
                    item = answers.pop(0)
                    args = {"case_id": self.case_id, "actor": self.runtime.role,
                            "finding_id": item.pop("finding"), **item}
                    tc = ToolCall(id=f"actual-sdk-call-{len(answers)}", name="mcp_lr_decision_record",
                                  type="function", arguments=json.dumps(args))
                    yield AssistantMessageChunk(content="", tool_calls=[tc],
                        usage_metadata=UsageMetadata(input_tokens=4, output_tokens=3, total_tokens=7))
                else:
                    overview = await call("case_overview")
                    with Session(repo.engine) as db:
                        count = len(db.exec(select(DecisionRow)).all())
                    value = {"status": "recorded", "recorded": count, "stale_checks": overview["stale_checks"]}
                    yield AssistantMessageChunk(content=json.dumps(value),
                        usage_metadata=UsageMetadata(input_tokens=4, output_tokens=3, total_tokens=7))

        monkeypatch.setattr(self.agent._react_agent, "_get_llm", lambda: OfflineDecisionProvider())

        async def call(name, **args):
            for key, value in (("case_id", self.case_id), ("actor", self.runtime.role)):
                if key in TOOL_INPUTS[name].model_fields:
                    args.setdefault(key, value)
            ability = self.agent.ability_manager.get("mcp_lr_" + name)
            assert ability is not None, (self.runtime.role, name)
            tool = Runner.resource_mgr.get_tool(ability.id)
            result = json.loads((await tool.invoke(args))["result"])
            calls.append((self.runtime.role, name, result["ok"]))
            assert result["ok"], result
            return result["data"]

        async def mock_model(query, session):
            role = self.runtime.role
            identities.append((id(self.agent), session.get_session_id()))
            # The stage marker is trusted wrapper state, not parsed model text.
            label = next(task for task in reversed(stages))
            if label == "record_decisions":
                # Real SDK ConfirmInterruptRail, stream checkpoint and resume;
                # only the LLM provider is substituted for this phase.
                async for chunk in real_stream(query, session=session):
                    yield chunk
                return
            if outstanding:
                tc = outstanding.pop()
                self.runtime.confirmation.authorize(tc)
                args = json.loads(tc.arguments)
                await call("decision_record", **args)
            if label == "docs":
                overview = await call("case_overview")
                assert overview["next"] is None
                for document in overview["documents"]:
                    lines = []
                    for number in range(1, document["pages"] + 1):
                        page = await call("doc_read", doc=document["doc"], pages=str(number))
                        assert not page.get("truncated")
                        lines += page_lines(document, page["text"])
                    title = next((ref, TITLES[text]) for ref, text in lines if text in TITLES)
                    version = "approved" if any(t == "版本：审批版" for _, t in lines) else (
                        "signed" if any(t == "版本：签署版" for _, t in lines) else "na")
                    await call("doc_classify", doc=document["doc"], doc_type=title[1],
                               version=version, evidence=[title[0]])
                    specs = (await call("field_spec", doc_type=title[1]))["fields"]
                    submitted = await call("fields_submit", doc=document["doc"], fields=[form(s, lines) for s in specs])
                    assert submitted["rejected"] == []
                    if title[1] in {"loan_contract", "guarantee_contract", "mortgage_contract", "trade_contract"}:
                        await call("seal_inspect", doc=document["doc"])
            if label == "cond":
                paragraphs = (await call("conditions_candidates"))["paragraphs"]
                conditions = []
                for p in paragraphs:
                    resolution = bool(re.fullmatch(r"(?:放款前)?(?:须|需|应)?提供(?:股东会|董事会)决议", p["text"]))
                    conditions.append({"text": p["text"], "refs": p["refs"], "confidence": 1 if resolution else .5,
                        "category": "documents" if resolution else "pre_disbursement",
                        "required_doc_types": ["board_resolution"] if resolution else [],
                        "bound_check_id": "C-DOC-002" if resolution else None})
                await call("conditions_submit", conditions=conditions)
            if label in {"cond", "completeness", "contract", "payment"}:
                specs = (await call("checks_list"))["checks"]
                owned = [s for s in specs if s["owner"] == role and s["id"] != "C-APR-002"]
                deterministic = [s["id"] for s in owned if s["kind"] == "deterministic"]
                if deterministic:
                    await call("checks_run", check_ids=deterministic)
                for spec in owned:
                    if spec["kind"] != "deterministic":
                        await call("semantic_judge", check_id=spec["id"])
            if label == "cond_close":
                await call("semantic_judge", check_id="C-APR-002")
            if label == "pending":
                await call("report_draft", summary="显式离线模型替身，仅验证工具链")
                ids, _ = self._pending()
                result = {"items": ids, "message": "离线测试全部真实待办"}
            elif label == "record_decisions":
                if answers:
                    item = answers.pop(0)
                    args = {"case_id": self.case_id, "actor": role, "finding_id": item.pop("finding"), **item}
                    tc = ToolCall(id=f"call-{len(answers)}", name="mcp_lr_decision_record", type="function",
                                  arguments=json.dumps(args))
                    self.runtime.confirmation.prepare(tc)
                    outstanding.append(tc)
                    yield {"type": "__interaction__", "payload": {"id": "interaction-" + tc.id, "value": {
                        "tool_call_id": tc.id, "tool_name": tc.name, "tool_args": args}}}
                    return
                overview = await call("case_overview")
                result = {"status": "recorded", "recorded": sum(t == "decision_record" for _, t, _ in calls),
                          "stale_checks": overview["stale_checks"]}
            elif label.startswith("refresh_"):
                assert label == "refresh_cond_close"
                await call("semantic_judge", check_id="C-APR-002")
                result = {"task_id": "cond_close", "summary": "实际刷新"}
            elif label == "report":
                await call("report_draft", summary="真实工具形成草稿，模型未运行")
                rendered = await call("report_render")
                result = {"verdict_text": "工具草稿", "report_path": str(rendered), "summary": "离线链路验证"}
            elif label != "pending":
                result = {"task_id": label, "summary": "显式离线工具执行"}
            yield {"type": "answer", "payload": {"output": json.dumps(result)}}

        monkeypatch.setattr(self.agent, "stream", mock_model)

    old_run = SingleContextBackend.run

    async def labeled(self, prompt, opts, schema_json, *, call_key=None):
        stages.append(opts["label"])
        try:
            value = await old_run(self, prompt, opts, schema_json, call_key=call_key)
            observed.append((opts["label"], repr(value)))
            return value
        except Exception as error:
            observed.append((opts["label"], type(error).__name__, str(error)))
            raise

    monkeypatch.setattr(SingleContextBackend, "_agent", install)
    monkeypatch.setattr(SingleContextBackend, "run", labeled)
    try:
        async with McpProcess(tmp_path / "lr", allowed_roots=[Path("data/dev")], port=0,
                              service_settings=repo.settings) as process:
            settings.mcp_port = process.port
            result = await run_single_context(Path("data/dev/dev-001"), repo=repo, settings=settings,
                                              out_dir=tmp_path / "out", officer=Officer())
        assert result.status == "awaiting_human", result
        assert result.scope == "single_context"
        assert stages[-1] == "report", (observed[-1], result.message)
        assert result.tokens_in > 0  # Explicit provider-fixture usage, not an external model.
        assert len({a for a, _ in identities}) == 1 and len({sid for _, sid in identities}) == 1
        assert {role for role, _, _ in calls} == {"doc_clerk", "condition_analyst", "completeness_reviewer",
                                               "contract_reviewer", "payment_reviewer", "chief_reviewer"}
        assert stages[-1] == "report" and "record_decisions" in stages
        assert len({f.check_id for f in repo.findings(result.case_id)}) == 20
        with Session(repo.engine) as db:
            decisions = db.exec(select(DecisionRow)).all()
            confirmations = db.exec(select(ToolConfirmationRow)).all()
            assert len(decisions) == len(confirmations) > 0 and all(c.consumed for c in confirmations)
            assert all(g.revoked for g in db.exec(select(AgentGrantRow)).all())
        assert repo.report(result.case_id).markdown
    finally:
        repo.engine.dispose()
