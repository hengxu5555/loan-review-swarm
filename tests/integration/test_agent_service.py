"""TL-R3.1 TL-R5.1 TL-R6.1 TL-R7.1 TL-R9.1: actual offline tools, synthetic source pages."""

import json
from pathlib import Path

import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas
from sqlmodel import Session, select

from loanreview.config import Settings
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.agent_service import AgentReviewService
from loanreview.mcp_server.confirmations import issue_tool_confirmation
from loanreview.rules import registry
from loanreview.schemas import CheckKind
from loanreview.store.agent_models import AgentAuditRow
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.repository import Repository


def make_case(tmp_path: Path, *, approval=False):
    source = tmp_path / "materials"
    source.mkdir()
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    output = Canvas(str(source / "document.pdf"))
    output.setFont("STSong-Light", 12)
    lines = (
        ["模拟授信批复，仅用于测试", "放款前须提供董事会决议，且须追加现金质押。"]
        if approval
        else ["模拟增值税发票，仅用于测试", "价税合计：1,130.00元", "更正价税合计：2,260.00元"]
    )
    for i, line in enumerate(lines):
        output.drawString(40, 790 - 30 * i, line)
    output.save()
    repo = Repository(
        Settings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/agent.db",
            var_dir=tmp_path / "var",
            data_dir=tmp_path / "data",
            lr_allowed_roots=str(source),
            llm_enabled=False,
        )
    )
    cid = open_agent_case(repo, source, "2026-10-22")
    run = begin_agent_run(repo, cid)
    service = AgentReviewService(repo)
    return repo, cid, run, service


def invoke(context, tool, role="chief_reviewer", *, expect=True, **arguments):
    _repo, cid, run, service = context
    result = service.dispatch(tool, arguments, principal=AgentPrincipal(role, cid, run.run_id))
    assert result["ok"] is expect, result
    assert len(json.dumps(result, ensure_ascii=False, separators=(",", ":"))) <= 6000
    return result.get("data") if expect else result["error"]


def classify_and_submit_missing(context, kind="invoice"):
    _, cid, _, _ = context
    invoke(
        context,
        "doc_classify",
        "doc_clerk",
        case_id=cid,
        doc="D01",
        doc_type=kind,
        version="na",
        evidence=["D01:L1.1"],
        actor="doc_clerk",
    )
    specs = invoke(context, "field_spec", "doc_clerk", doc_type=kind)["fields"]
    fields = [
        {"key": s["key"], "value": None, "note": "合成本地负向用例：该字段未载明"} for s in specs if s["required"]
    ]
    invoke(context, "fields_submit", "doc_clerk", case_id=cid, doc="D01", fields=fields, actor="doc_clerk")


def run_all(context):
    _, cid, _, _ = context
    for spec in registry.all_specs().values():
        if spec.check_id == "C-APR-002":
            continue
        deterministic = spec.kind == CheckKind.DETERMINISTIC
        invoke(
            context,
            "checks_run" if deterministic else "semantic_judge",
            spec.owner_role,
            case_id=cid,
            actor=spec.owner_role,
            **({"check_ids": [spec.check_id]} if deterministic else {"check_id": spec.check_id}),
        )
    invoke(context, "semantic_judge", "condition_analyst", case_id=cid, actor="condition_analyst", check_id="C-APR-002")


def test_permissions_dependencies_grounding_and_append_only_audit(tmp_path):
    ctx = make_case(tmp_path)
    repo, cid, _, _ = ctx
    assert (
        invoke(
            ctx,
            "checks_run",
            "payment_reviewer",
            expect=False,
            case_id=cid,
            actor="payment_reviewer",
            check_ids=["C-USE-003"],
        )["code"]
        == "E_DEPENDENCY"
    )
    assert (
        invoke(
            ctx,
            "doc_classify",
            "chief_reviewer",
            expect=False,
            case_id=cid,
            doc="D01",
            doc_type="invoice",
            version="na",
            evidence=["D01:L1.1"],
            actor="doc_clerk",
        )["code"]
        == "E_ACTOR"
    )
    assert invoke(ctx, "case_overview", expect=False, case_id="foreign")["code"] == "E_ACTOR"
    classify_and_submit_missing(ctx)
    values = invoke(
        ctx,
        "fields_submit",
        "doc_clerk",
        case_id=cid,
        doc="D01",
        actor="doc_clerk",
        fields=[{"key": "total_with_tax", "value": "999999", "refs": ["D01:L1.2"], "note": "伪造金额不应接受"}],
    )
    assert values["rejected"][0]["code"] == "E_UNGROUNDED"
    with Session(repo.engine) as session:
        rows = session.exec(select(AgentAuditRow)).all()
        assert len(rows) == 7 and sum(not row.ok for row in rows) == 3
    with pytest.raises(Exception, match="append-only"), repo.engine.begin() as connection:
        connection.exec_driver_sql("DELETE FROM agent_tool_calls")


def test_complete_negative_case_confirmation_and_report_export(tmp_path):
    ctx = make_case(tmp_path)
    repo, cid, run, service = ctx
    classify_and_submit_missing(ctx)
    run_all(ctx)
    before = [f.finding_id for f in repo.findings(cid)]
    run_all(ctx)
    assert before == [f.finding_id for f in repo.findings(cid)]
    draft = invoke(
        ctx, "report_draft", case_id=cid, actor="chief_reviewer", summary="本地负向用例：资料缺失项须人工处理。"
    )
    assert draft["verdict"] == "escalate"
    chief = AgentPrincipal("chief_reviewer", cid, run.run_id)
    for finding in repo.findings(cid):
        if finding.status.value != "needs_human":
            continue
        args = {
            "case_id": cid,
            "actor": chief.actor,
            "finding_id": finding.finding_id,
            "action": "REQUEST_DOCS",
            "comment": "模拟审核员确认资料不足，请补充材料。",
        }
        denied = service.dispatch("decision_record", args, principal=chief)
        assert denied["error"]["code"] == "E_STATE"
        nonce = issue_tool_confirmation(repo, chief, "decision_record", args, finding.finding_id, "合成用例审核员")
        accepted = service.dispatch("decision_record", args, principal=chief, confirmation_nonce=nonce)
        assert accepted["ok"], accepted
    summary = "合成流程最终人工摘要：已核对待办，未知签章要求补证。"
    invoke(ctx, "report_draft", case_id=cid, actor=chief.actor, summary=summary)
    rendered = invoke(ctx, "report_render", case_id=cid, actor=chief.actor)
    assert Path(rendered["markdown_path"]).read_text().startswith("# 放款审核意见书")
    assert "<html" in Path(rendered["html_path"]).read_text()
    args = {"case_id": cid, "actor": chief.actor}
    assert service.dispatch("report_finalize", args, principal=chief)["error"]["code"] == "E_STATE"
    nonce = issue_tool_confirmation(repo, chief, "report_finalize", args, "finalize-1")
    finalized = service.dispatch("report_finalize", args, principal=chief, confirmation_nonce=nonce)
    assert finalized["ok"] and finalized["data"]["status"] == "decided", finalized
    assert finalized["data"]["verdict"] != "approve"
    assert repo.report(cid).summary == summary
    assert summary in Path(finalized["data"]["html_path"]).read_text()
    assert not service.dispatch("report_finalize", args, principal=chief, confirmation_nonce=nonce)["ok"]


def test_changed_field_invalidates_only_relevant_checks_and_no_old_cache_reuse(tmp_path):
    ctx = make_case(tmp_path)
    repo, cid, _, _ = ctx
    classify_and_submit_missing(ctx)
    run_all(ctx)
    original = {f.check_id: f.finding_id for f in repo.findings(cid)}
    for amount, ref in [("1130", "D01:L1.2"), ("2260", "D01:L1.3"), ("1130", "D01:L1.2")]:
        invoke(
            ctx,
            "fields_submit",
            "doc_clerk",
            case_id=cid,
            doc="D01",
            actor="doc_clerk",
            fields=[{"key": "total_with_tax", "value": amount, "refs": [ref], "note": "按引用更正，保留原提交历史"}],
        )
        overview = invoke(ctx, "case_overview", case_id=cid)
        assert "C-USE-003" in overview["stale_checks"] and "C-APR-001" not in overview["stale_checks"]
        assert (
            invoke(ctx, "report_draft", expect=False, case_id=cid, actor="chief_reviewer", summary="")["code"]
            == "E_DEPENDENCY"
        )
        run_all(ctx)
        assert next(f.finding_id for f in repo.findings(cid) if f.check_id == "C-APR-001") == original["C-APR-001"]
    assert not invoke(ctx, "case_overview", case_id=cid)["stale_checks"]


def test_draft_cannot_overwrite_finalization_after_initial_state_check(tmp_path, monkeypatch):
    """A second connection finalizes between draft preflight and its write transaction."""
    ctx = make_case(tmp_path)
    repo, cid, run, service = ctx
    classify_and_submit_missing(ctx)
    run_all(ctx)
    invoke(ctx, "report_draft", case_id=cid, actor="chief_reviewer", summary="原始草稿")
    chief = AgentPrincipal("chief_reviewer", cid, run.run_id)
    for finding in repo.findings(cid):
        if finding.status.value != "needs_human":
            continue
        args = {
            "case_id": cid, "actor": chief.actor, "finding_id": finding.finding_id,
            "action": "REQUEST_DOCS", "comment": "合成用例确认补件",
        }
        nonce = issue_tool_confirmation(repo, chief, "decision_record", args, finding.finding_id)
        assert service.dispatch("decision_record", args, principal=chief, confirmation_nonce=nonce)["ok"]
    real_ensure = service._ensure_current
    finalized = []

    def finalize_after_preflight(case_id):
        real_ensure(case_id)
        other = Repository(repo.settings)
        other.adjudication_complete(case_id)
        other.finalize(case_id)
        finalized.append(other.report(case_id).model_dump_json())

    monkeypatch.setattr(service, "_ensure_current", finalize_after_preflight)
    result = service.dispatch(
        "report_draft", {"case_id": cid, "actor": chief.actor, "summary": "不可覆盖的迟到草稿"}, principal=chief,
    )
    assert not result["ok"] and result["error"]["code"] == "E_STATE", result
    with Session(repo.engine) as session:
        assert repo._case(session, cid).status == "decided"
    assert repo.report(cid).model_dump_json() == finalized[0]


def test_cannot_bind_only_harmless_substring_of_compound_condition(tmp_path):
    ctx = make_case(tmp_path, approval=True)
    _, cid, _, _ = ctx
    classify_and_submit_missing(ctx, "credit_approval")
    error = invoke(
        ctx,
        "conditions_submit",
        "condition_analyst",
        expect=False,
        case_id=cid,
        actor="condition_analyst",
        conditions=[
            {
                "text": "提供董事会决议",
                "category": "documents",
                "required_doc_types": ["board_resolution"],
                "bound_check_id": "C-DOC-002",
                "refs": ["D01:L1.2"],
                "confidence": 1,
            }
        ],
    )
    assert error["code"] == "E_INVALID"
    invoke(
        ctx,
        "conditions_submit",
        "condition_analyst",
        case_id=cid,
        actor="condition_analyst",
        conditions=[
            {
                "text": "放款前须提供董事会决议，且须追加现金质押。",
                "category": "pre_disbursement",
                "required_doc_types": [],
                "bound_check_id": None,
                "refs": ["D01:L1.2"],
                "confidence": 1,
            }
        ],
    )
    assert ctx[0].facts(cid).approval_conditions[0].parse_confidence == 0.5
