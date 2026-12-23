"""Explicit fake client; no network or model result is used by these regressions."""

from pathlib import Path

import pytest
from PIL import Image
from sqlmodel import Session, select

from loanreview.config import Settings
from loanreview.llm.structured import StructuredResult, Usage
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.envelope import AgentToolError
from loanreview.review.agent_engine import run_checks
from loanreview.schemas import Evidence, Fact, PayeeLicenseFacts, TradeContractFacts
from loanreview.semantic.model import Relation
from loanreview.store.agent_models import AgentCheckStampRow
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.db import transaction
from loanreview.store.models import CaseRow, FindingRow, RunRow
from loanreview.store.repository import Conflict, Repository


def prepare(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    Image.new("RGB", (80, 80), "white").save(source / "page.png")
    repo = Repository(
        Settings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/review.db",
            var_dir=tmp_path / "var",
            lr_allowed_roots=str(tmp_path),
            llm_enabled=True,
            llm_api_base="https://synthetic.invalid/v1",
            llm_model_main="explicit-test-double",
        )
    )
    cid = open_agent_case(repo, source, "2026-09-10")
    facts = repo.facts(cid)
    doc_id = facts.documents[0].doc_id
    facts.payee_license = PayeeLicenseFacts(
        doc_id=doc_id,
        business_scope=Fact[str](
            value="金属材料销售",
            confidence=0.99,
            evidence=Evidence(doc_id=doc_id, page=1, text="隔离单元测试经营范围：金属材料销售"),
        ),
    )
    facts.trade_contracts = [
        TradeContractFacts(
            doc_id=doc_id,
            subject=Fact[str](
                value="钢材",
                confidence=0.99,
                evidence=Evidence(doc_id=doc_id, page=1, text="隔离单元测试采购标的：钢材"),
            ),
        )
    ]
    with transaction(repo.engine) as session:
        case = session.get(CaseRow, cid)
        case.facts_json = facts.model_dump_json()
        session.add(case)
    run = begin_agent_run(repo, cid)
    return repo, cid, run, facts, AgentPrincipal("payment_reviewer", cid, run.run_id)


def install_client(monkeypatch, usage, *, before=None):
    calls = []

    class FakeClient:
        def __init__(self, settings, *, usage_sink):
            self.usage_sink = usage_sink

        def call(self, **kwargs):
            calls.append("requested")
            if before:
                before()
            self.usage_sink(usage)
            calls.append("returned")
            return StructuredResult(
                Relation(
                    relation="compatible",
                    confidence=0.99,
                    reason="仅为隔离测试的模拟回复",
                    evidence_ids=["field-0", "field-1"],
                ),
                usage,
                "explicit-test-double",
            )

    monkeypatch.setattr("loanreview.review.agent_engine.StructuredClient", FakeClient)
    return calls


@pytest.mark.parametrize("usage", [Usage(attempts=1), Usage(input_tokens=10, attempts=2, verified=False)])
def test_missing_or_partially_unverified_usage_persists_failure_without_any_finding(tmp_path, monkeypatch, usage):
    from loanreview.harness.budget import BudgetCheckpoint
    from loanreview.swarm.control import RunControl

    repo, cid, run, facts, principal = prepare(tmp_path)
    calls = install_client(monkeypatch, usage)
    with pytest.raises(AgentToolError, match="不可核实") as failure:
        run_checks(repo, principal, facts, ["C-USE-005"], [], semantic=True)
    assert failure.value.code == "E_STATE" and calls == ["requested"]
    with Session(repo.engine) as session:
        row = session.get(RunRow, run.run_id)
        assert row.status == "failed" and "用量" in row.error
        assert row.tokens_in == usage.input_tokens
        assert not session.exec(select(FindingRow).where(FindingRow.case_id == cid)).all()
        assert not session.exec(select(AgentCheckStampRow).where(AgentCheckStampRow.case_id == cid)).all()
    with pytest.raises(Conflict):
        run_checks(repo, principal, facts, ["C-USE-005"], [], semantic=True)
    assert calls == ["requested"]
    control = RunControl(600000)
    BudgetCheckpoint(repo, run.run_id, control)()
    assert control.failed.is_set()


@pytest.mark.parametrize("usage", [Usage(cached=True), Usage(input_tokens=11, output_tokens=7, attempts=1)])
def test_verified_positive_usage_and_cached_zero_remain_valid(tmp_path, monkeypatch, usage):
    repo, _cid, run, facts, principal = prepare(tmp_path)
    calls = install_client(monkeypatch, usage)
    findings = run_checks(repo, principal, facts, ["C-USE-005"], [], semantic=True)
    assert calls == ["requested", "returned"] and len(findings) == 1
    with Session(repo.engine) as session:
        original = session.get(RunRow, run.run_id)
        assert original.status == "running"
        assert (original.tokens_in, original.tokens_out) == (usage.input_tokens, usage.output_tokens)


@pytest.mark.parametrize("verified", [True, False])
def test_inflight_usage_is_recorded_on_captured_run_after_rebinding(tmp_path, monkeypatch, verified):
    repo, cid, old, facts, principal = prepare(tmp_path)
    next_runs = []

    def rebind():
        with transaction(repo.engine) as session:
            original = session.get(RunRow, old.run_id)
            original.status = "completed"
            case = session.get(CaseRow, cid)
            case.status = "drafted"
            session.add(original)
            session.add(case)
        next_runs.append(begin_agent_run(repo, cid))

    install_client(monkeypatch, Usage(input_tokens=9, output_tokens=3, attempts=1, verified=verified), before=rebind)
    with pytest.raises(Conflict if verified else AgentToolError):
        run_checks(repo, principal, facts, ["C-USE-005"], [], semantic=True)
    with Session(repo.engine) as session:
        original, current = session.get(RunRow, old.run_id), session.get(RunRow, next_runs[0].run_id)
        assert (original.tokens_in, original.tokens_out) == (9, 3)
        assert original.status == ("completed" if verified else "failed")
        assert (current.tokens_in, current.tokens_out, current.status) == (0, 0, "running")
        assert not session.exec(select(FindingRow).where(FindingRow.case_id == cid)).all()
