"""Re-execution/import regressions using synthetic source PDFs and isolated stores."""

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Barrier, Event

import pytest
from pydantic import SecretStr
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas
from sqlmodel import Session, select

from loanreview.config import Settings
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.agent_service import AgentReviewService
from loanreview.mcp_server.envelope import AgentToolError
from loanreview.review.agent_engine import run_checks
from loanreview.review.dependencies import fingerprint, stamp_context
from loanreview.schemas import FindingStatus, Policy, PolicyWhen, Predicate
from loanreview.store.agent_models import AgentCaseRow
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.db import transaction
from loanreview.store.models import CaseRow, HumanQueueRow, PolicyRow, RunRow
from loanreview.store.repository import Repository


def make_repo(tmp_path: Path, pages=None):
    source = tmp_path / "source"
    source.mkdir()
    output = Canvas(str(source / "approval.pdf"))
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    for lines in pages or [
        ["模拟授信批复，仅用于并发和缓存回归测试", "有效期自：2026年1月1日", "有效期至：2027年1月1日"]
    ]:
        output.setFont("STSong-Light", 12)
        for i, line in enumerate(lines):
            output.drawString(40, 790 - i * 30, line)
        output.showPage()
    output.save()
    repo = Repository(
        Settings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/db.sqlite",
            var_dir=tmp_path / "var",
            data_dir=tmp_path / "data",
            lr_allowed_roots=str(tmp_path),
            llm_enabled=False,
        )
    )
    return repo, source


def prepared(tmp_path: Path):
    repo, source = make_repo(tmp_path)
    cid = open_agent_case(repo, source, "2026-09-10")
    run = begin_agent_run(repo, cid)
    service = AgentReviewService(repo)
    service.docs.classify(cid, "D01", "credit_approval", "na", ["D01:L1.1"])
    fields = [
        {"key": spec["key"], "value": None, "note": "测试页未载明"}
        for spec in service.docs.field_spec("credit_approval")["fields"]
        if spec["required"]
    ]
    service.docs.submit(cid, "D01", fields)
    assert not service.docs.submit(
        cid,
        "D01",
        [
            {"key": "valid_from", "value": "2026-01-01", "refs": ["D01:L1.2"], "note": "按原文补录"},
            {"key": "valid_to", "value": "2027-01-01", "refs": ["D01:L1.3"], "note": "按原文补录"},
        ],
    )["rejected"]
    facts = service._sync(cid)
    principal = AgentPrincipal("condition_analyst", cid, run.run_id)
    return repo, cid, run, service, facts, principal


def restrictive_policy():
    return Policy(
        policy_id="P-0001",
        check_id="C-APR-001",
        title="模拟测试收紧口径",
        when=PolicyWhen(
            all=[
                Predicate(path="approval.valid_from.value", op="exists"),
                Predicate(path="approval.valid_to.value", op="exists"),
            ]
        ),
        effect=FindingStatus.FAIL,
        rationale="隔离测试明确验证新运行使用新冻结口径",
        source_decision_ids=["synthetic-fixture-decision"],
        status="ACTIVE",
        created_by="测试",
        approved_by="模拟审核员",
    )


def test_new_policy_snapshot_invalidates_old_check_but_not_running_snapshot(tmp_path):
    repo, cid, run, service, facts, principal = prepared(tmp_path)
    old = run_checks(repo, principal, facts, ["C-APR-001"], [], semantic=False)[0]
    assert old.status == FindingStatus.PASS
    policy = restrictive_policy()
    with transaction(repo.engine) as session:
        session.add(
            PolicyRow(
                policy_id=policy.policy_id, version=policy.version, status="ACTIVE", payload=policy.model_dump_json()
            )
        )
    assert run_checks(repo, principal, facts, ["C-APR-001"], [], semantic=False)[0].finding_id == old.finding_id
    with transaction(repo.engine) as session:
        persisted = session.get(RunRow, run.run_id)
        persisted.status = "completed"
        session.add(persisted)
        case = session.get(CaseRow, cid)
        case.status = "drafted"
        session.add(case)
    next_run = begin_agent_run(repo, cid)
    assert "C-APR-001" in service._stale(cid, facts)
    new = run_checks(
        repo, AgentPrincipal(principal.actor, cid, next_run.run_id), facts, ["C-APR-001"], [policy], semantic=False
    )[0]
    assert new.finding_id != old.finding_id and new.status == FindingStatus.FAIL
    assert new.policy_refs == ["P-0001@1"]
    assert "C-APR-001" not in service._stale(cid, facts)
    assert repo.policies(active_only=True)[0].hit_count == 1
    assert (
        run_checks(
            repo, AgentPrincipal(principal.actor, cid, next_run.run_id), facts, ["C-APR-001"], [policy], semantic=False
        )[0].finding_id
        == new.finding_id
    )
    assert repo.policies(active_only=True)[0].hit_count == 1


def test_stamp_covers_model_threshold_rule_and_policy_dependencies(tmp_path, monkeypatch):
    repo, _cid, run, _service, facts, _principal = prepared(tmp_path)
    context = stamp_context(repo, run)
    before = fingerprint(facts, "C-USE-001", [], **context)
    repo.settings.llm_enabled = True
    repo.settings.llm_api_base = "http://localhost:9999/v1"
    repo.settings.llm_model_main = "offline-test-model"
    repo.settings.llm_api_key = SecretStr("never-transmitted-test-key")
    after_context = stamp_context(repo, run)
    assert after_context["judge_signature"] != context["judge_signature"]
    assert "never-transmitted-test-key" not in json.dumps(after_context)
    assert fingerprint(facts, "C-USE-001", [], **after_context) != before
    assert fingerprint(facts, "C-APR-001", [], **after_context) == fingerprint(facts, "C-APR-001", [], **context)
    after_context["semantic_threshold"] = 0.99
    assert fingerprint(facts, "C-USE-001", [], **after_context) != fingerprint(
        facts, "C-USE-001", [], **stamp_context(repo, run)
    )
    policy = restrictive_policy()
    policy.when = PolicyWhen(
        all=[Predicate(path="review_date", op="exists"), Predicate(path="payee_license.name.value", op="exists")]
    )
    context["policy_snapshot"] = json.dumps([policy.model_dump(mode="json")])
    changed = facts.model_copy(deep=True)
    from loanreview.schemas import Fact, PayeeLicenseFacts

    changed.payee_license = PayeeLicenseFacts(doc_id="synthetic", name=Fact[str](value="模拟公司"))
    assert fingerprint(facts, "C-APR-001", [], **context) != fingerprint(changed, "C-APR-001", [], **context)
    policy_stamp = fingerprint(facts, "C-APR-001", [], **context)
    policy.hit_count = 50
    context["policy_snapshot"] = json.dumps([policy.model_dump(mode="json")])
    assert fingerprint(facts, "C-APR-001", [], **context) == policy_stamp
    from loanreview.rules import registry

    specs = registry.all_specs()
    specs["C-APR-001"] = specs["C-APR-001"].model_copy(update={"version": "synthetic-version-change"})
    monkeypatch.setattr(registry, "all_specs", lambda: specs)
    assert fingerprint(facts, "C-APR-001", [], **context) != policy_stamp


def test_pending_escalation_survives_recalculation_and_repeated_start(tmp_path):
    repo, cid, run, _service, facts, principal = prepared(tmp_path)
    first = run_checks(repo, principal, facts, ["C-APR-001"], [], semantic=False)[0]
    assert begin_agent_run(repo, cid).run_id == run.run_id
    with transaction(repo.engine) as session:
        session.add(
            HumanQueueRow(
                id="pending-test",
                case_id=cid,
                check_id=first.check_id,
                subject_key=first.subject_key,
                reason="模拟测试仍待人工核对",
            )
        )
        row = session.get(CaseRow, cid)
        facts.review_date = date(2026, 10, 1)
        row.facts_json = facts.model_dump_json()
        session.add(row)
    new = run_checks(repo, principal, facts, ["C-APR-001"], [], semantic=False)[0]
    assert new.status == FindingStatus.NEEDS_HUMAN
    assert run_checks(repo, principal, facts, ["C-APR-001"], [], semantic=False)[0].finding_id == new.finding_id
    with Session(repo.engine) as session:
        assert len(repo._pending(session, cid)) == 1


@pytest.mark.parametrize("different_date", [False, True])
def test_same_content_concurrent_folders_do_not_merge_and_validate_date(tmp_path, monkeypatch, different_date):
    repo, source = make_repo(tmp_path)
    alternate = tmp_path / "alternate"
    alternate.mkdir()
    shutil.copyfile(source / "approval.pdf", alternate / "renamed.pdf")
    import loanreview.docs.ingest as ingest

    original = ingest.load_agent_bundle
    barrier = Barrier(2)

    def delayed(*args, **kwargs):
        result = original(*args, **kwargs)
        barrier.wait(timeout=10)
        return result

    monkeypatch.setattr(ingest, "load_agent_bundle", delayed)

    def load(args):
        path, day = args
        try:
            return open_agent_case(repo, path, day)
        except AgentToolError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(load, [(source, "2026-09-10"), (alternate, "2026-09-11" if different_date else "2026-09-10")])
        )
    if different_date:
        assert results.count("E_CONFLICT") == 1
    else:
        assert results[0] == results[1]
    with Session(repo.engine) as session:
        cases = session.exec(select(CaseRow)).all()
        assert len(cases) == 1 and len(session.exec(select(AgentCaseRow)).all()) == 1
        assert len(list((Path(cases[0].source_dir) / "docs").iterdir())) == 1
    assert len(list((repo.settings.var_dir / "agent_cases").iterdir())) == 1


def test_condition_candidates_ignore_split_synthetic_scan_footer_without_losing_obligations(tmp_path):
    repo, source = make_repo(tmp_path, [
        ["授信批复", "放款前提条件：须提供董事会决议", "示例银行/所有主体和号码均为虚构", "1/2"],
        ["2/3", "示例银行/所有主体和号码均为虚构，仍须核对合同", "落实抵押登记。", "2/2"],
    ])
    cid = open_agent_case(repo, source, "2026-09-10")
    begin_agent_run(repo, cid)
    service = AgentReviewService(repo)
    service.docs.classify(cid, "D01", "credit_approval", "na", ["D01:L1.1"])
    candidates = service._candidates(cid)
    assert [c["text"] for c in candidates] == [
        "须提供董事会决议", "2/3", "示例银行/所有主体和号码均为虚构，仍须核对合同", "落实抵押登记。", "2/2"]


def test_condition_section_crosses_page_and_unumbered_rows_are_not_empty(tmp_path):
    repo, source = make_repo(
        tmp_path,
        [
            ["模拟授信批复，仅用于多页条件回归", "放款条件：",
             "示例银行 / 全部主体与号码均为虚构 / 数字 PDF 测试样本 | 1 / 2"],
            ["(1)提供董事会决议。", "落实模拟抵押登记。"],
        ],
    )
    cid = open_agent_case(repo, source, "2026-09-10")
    begin_agent_run(repo, cid)
    service = AgentReviewService(repo)
    service.docs.classify(cid, "D01", "credit_approval", "na", ["D01:L1.1"])
    candidates = service._candidates(cid)
    assert any("提供董事会决议" in item["text"] for item in candidates)
    assert any("落实模拟抵押登记" in item["text"] for item in candidates)
    assert all("测试样本" not in item["text"] for item in candidates)
    with pytest.raises(AgentToolError):
        service._submit_conditions(cid, [])


def test_empty_approval_condition_receipt_still_requires_independent_review(tmp_path):
    repo, cid, _run, service, facts, principal = prepared(tmp_path)
    service._submit_conditions(cid, [])
    result = run_checks(repo, principal, facts, ["C-APR-002"], [], semantic=True)
    assert len(result) == 1 and result[0].status == FindingStatus.NEEDS_HUMAN
    assert result[0].subject_key == "empty-condition-review"
    assert "通读批复" in result[0].message


def test_unchanged_repeat_and_new_run_keep_completed_human_decision(tmp_path):
    from loanreview.api.contracts import DecisionRequest

    repo, cid, run, _service, facts, principal = prepared(tmp_path)
    original = run_checks(repo, principal, facts, ["C-APR-001"], [], semantic=False)[0]
    with transaction(repo.engine) as session:
        row = session.get(CaseRow, cid)
        row.status = "drafted"
        session.add(row)
    response = repo.decide(
        original.finding_id,
        DecisionRequest(action="CONFIRM", comment="隔离测试审核员确认原文有效期", reviewer="模拟审核员"),
    )
    assert (
        run_checks(repo, principal, facts, ["C-APR-001"], [], semantic=False)[0].finding_id
        == response.finding.finding_id
    )
    with transaction(repo.engine) as session:
        persisted = session.get(RunRow, run.run_id)
        persisted.status = "completed"
        session.add(persisted)
    next_run = begin_agent_run(repo, cid)
    result = run_checks(
        repo, AgentPrincipal(principal.actor, cid, next_run.run_id), facts, ["C-APR-001"], [], semantic=False
    )[0]
    assert result.finding_id == response.finding.finding_id and result.producer.kind == "human"


def test_new_run_refreshes_authoritative_invoice_registry(tmp_path):
    from loanreview.store.models import InvoiceRow

    repo, cid, run, _service, _facts, _principal = prepared(tmp_path)
    with transaction(repo.engine) as session:
        session.add(InvoiceRow(invoice_no="SYNTHETIC-REG-001", case_id="synthetic-other-case", amount="100.00"))
        persisted = session.get(RunRow, run.run_id)
        persisted.status = "completed"
        session.add(persisted)
        case = session.get(CaseRow, cid)
        case.status = "drafted"
        session.add(case)
    assert repo.facts(cid).invoice_registry == []
    begin_agent_run(repo, cid)
    assert repo.facts(cid).invoice_registry[0].invoice_no == "SYNTHETIC-REG-001"


def test_parallel_human_decision_is_not_overwritten_by_inflight_check(tmp_path, monkeypatch):
    from loanreview.api.contracts import DecisionRequest
    from loanreview.rules import registry
    from loanreview.store.repository import Conflict

    repo, cid, _run, _service, facts, principal = prepared(tmp_path)
    first = run_checks(repo, principal, facts, ["C-APR-001"], [], semantic=False)[0]
    with transaction(repo.engine) as session:
        row = session.get(CaseRow, cid)
        facts.review_date = date(2026, 10, 1)
        row.facts_json, row.status = facts.model_dump_json(), "drafted"
        session.add(row)
    started, release = Event(), Event()
    original = registry.get("C-APR-001")

    def delayed(current_facts):
        started.set()
        assert release.wait(timeout=10)
        return original.fn(current_facts)

    monkeypatch.setitem(registry._REGISTRY, "C-APR-001", registry.RegisteredCheck(spec=original.spec, fn=delayed))
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run_checks, repo, principal, facts, ["C-APR-001"], [], semantic=False)
        try:
            assert started.wait(timeout=10)
            decided = repo.decide(
                first.finding_id,
                DecisionRequest(action="CONFIRM", reviewer="模拟审核员", comment="隔离并发测试人工确认原文"),
            )
        finally:
            release.set()
        with pytest.raises(Conflict, match="结论或人工裁决"):
            future.result(timeout=10)
    with Session(repo.engine) as session:
        from loanreview.store.finding_repo import current_findings

        head = current_findings(session, cid)[0]
        assert head.finding_id == decided.finding.finding_id and head.producer.kind == "human"


@pytest.mark.parametrize("mutation", ["field", "classification"])
def test_document_mutation_atomically_blocks_old_draft_finalization(tmp_path, mutation):
    from loanreview.store.repository import Conflict

    repo, cid, _run, service, _facts, _principal = prepared(tmp_path)
    with transaction(repo.engine) as session:
        case = session.get(CaseRow, cid)
        case.status = "drafted"
        case.report_json = '{"stale":"synthetic report marker"}'
        session.add(case)
    if mutation == "field":
        service.docs.submit(cid, "D01", [{"key": "used_amount", "value": None, "note": "实际原文未载明，要求核对"}])
    else:
        service.docs.classify(cid, "D01", "credit_approval", "na", ["D01:L1.1"])
    with Session(repo.engine) as session:
        case = session.get(CaseRow, cid)
        assert case.status == "reviewing" and case.report_json is None
    with pytest.raises(Conflict, match="请先完成审核"):
        repo.finalize(cid)


@pytest.mark.parametrize("concurrent_change", ["finalize", "facts"])
def test_condition_submission_rechecks_state_and_facts_in_write_transaction(tmp_path, monkeypatch, concurrent_change):
    from loanreview.store.repository import Conflict

    repo, cid, _run, service, facts, _principal = prepared(tmp_path)
    injected = False

    def after_initial_read(_case_id):
        nonlocal injected
        if injected:
            return []
        injected = True
        with transaction(repo.engine) as session:
            row = session.get(CaseRow, cid)
            if concurrent_change == "finalize":
                row.status, row.report_json = "decided", '{"synthetic":"immutable final report"}'
            else:
                newer = facts.model_copy(deep=True)
                newer.review_date = date(2026, 10, 2)
                row.review_date, row.facts_json = newer.review_date.isoformat(), newer.model_dump_json()
            session.add(row)
        return []

    monkeypatch.setattr(service, "_candidates", after_initial_read)
    with pytest.raises((AgentToolError, Conflict)):
        service._submit_conditions(cid, [])
    with Session(repo.engine) as session:
        row = session.get(CaseRow, cid)
        if concurrent_change == "finalize":
            assert row.status == "decided" and row.report_json == '{"synthetic":"immutable final report"}'
        else:
            assert repo.facts(cid).review_date == date(2026, 10, 2)


def test_inserting_grounded_condition_preserves_legacy_id_without_collision(tmp_path):
    repo, source = make_repo(
        tmp_path,
        [["模拟授信批复，仅用于条件编号回归", "附加安排：办理模拟保险。", "放款前须提供董事会决议。"]],
    )
    cid = open_agent_case(repo, source, "2026-09-10")
    begin_agent_run(repo, cid)
    service = AgentReviewService(repo)
    service.docs.classify(cid, "D01", "credit_approval", "na", ["D01:L1.1"])
    existing = {
        "text": "放款前须提供董事会决议。",
        "refs": ["D01:L1.3"],
        "category": "documents",
        "required_doc_types": ["board_resolution"],
        "bound_check_id": "C-DOC-002",
        "confidence": 0.95,
    }
    service._submit_conditions(cid, [existing])
    legacy_id = f"{cid}:cond:1"
    with transaction(repo.engine) as session:
        row = session.get(CaseRow, cid)
        facts = repo.facts(cid)
        facts.approval_conditions[0].cond_id = legacy_id
        row.facts_json = facts.model_dump_json()
        session.add(row)
    extra = {
        "text": "附加安排：办理模拟保险。",
        "refs": ["D01:L1.2"],
        "category": "pre_disbursement",
        "required_doc_types": [],
        "bound_check_id": None,
        "confidence": 0.95,
    }
    response = service._submit_conditions(cid, [extra, existing])
    assert len(set(response["cond_ids"])) == 2 and response["cond_ids"][1] == legacy_id
    assert service._submit_conditions(cid, [extra, existing])["cond_ids"] == response["cond_ids"]
