"""Isolated executor substitutes exercise host failures; no real model or sealed data."""

import importlib
import json
from dataclasses import asdict
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlmodel import Session

from evals.artifacts import ROOT
from evals.context import apply_context, load_context, parse_context
from evals.run import repository_for
from loanreview.harness.run_case import RunResult
from loanreview.harness.run_evidence import read_events, recovery, run_ids
from loanreview.harness.settings import Settings
from loanreview.schemas import CaseFacts
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.models import CaseRow, InvoiceRow


def configured_settings(**extra):
    alias = {"api_base": "https://invalid.invalid/v1", "api_key": "synthetic-key", "model": "mock-only"}
    return Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias, **extra)


class FakeProcess:
    fail_start = False
    fail_close = False
    port = 45678

    def __init__(self, home, **options):
        self.database = home / "review.db"

    async def __aenter__(self):
        if self.fail_start:
            raise RuntimeError("synthetic startup failure")
        return self

    async def __aexit__(self, *exc):
        if self.fail_close:
            raise RuntimeError("synthetic cleanup failure")

    def case_state(self):
        return None


def materialize(repo, case_dir, out_dir):
    cid = open_agent_case(repo, case_dir)
    run = begin_agent_run(repo, cid)
    repo.record_swarm_usage(run.run_id, 17, 9)
    folder = out_dir / run.run_id
    folder.mkdir(parents=True)
    trajectory = folder / "trajectory.jsonl"
    event = {"kind": "model_call", "data": {"input_tokens": 17, "output_tokens": 9}}
    trajectory.write_text(json.dumps(event) + '\n{"kind":')
    result = RunResult("completed", cid, run.run_id, tokens_in=17, tokens_out=9,
                       trajectory=str(trajectory), model_executed=True)
    (folder / "result.json").write_text(json.dumps(asdict(result)))
    return result


@pytest.mark.parametrize("mode", ["team", "flow", "single", "evolution"])
async def test_executor_failure_recovers_real_usage_state_and_truncated_trajectory(tmp_path, monkeypatch, mode):
    async def crash(case_dir, *, repo, out_dir, **kwargs):
        materialize(repo, case_dir, out_dir)
        raise OSError("synthetic export failure")

    monkeypatch.setattr(FakeProcess, "fail_start", False)
    monkeypatch.setattr(FakeProcess, "fail_close", False)
    if mode == "single":
        module = importlib.import_module("evals.run_agent")
        async def crash_single(role, card, case_dir, **kwargs):
            assert kwargs["seed"]["facts"]["invoice_registry"] == []
            assert kwargs["seed"]["facts"]["entrusted_payment_threshold"] == "500000.00"
            return await crash(case_dir, **kwargs)
        monkeypatch.setattr("loanreview.harness.single.run_member", crash_single)
        operation = module.evaluate_agent("contract_reviewer", case_ids=["contract_reviewer-01-dev-010"],
                                          settings=configured_settings(), out_dir=tmp_path, execute_models=True)
    elif mode == "evolution":
        module = importlib.import_module("evals.evolution_agents")
        monkeypatch.setattr(module, "run_case", crash)
        operation = module.evaluate_evolution(settings=configured_settings(), out_dir=tmp_path, execute_models=True)
    else:
        module = importlib.import_module("evals.run")
        if mode == "flow":
            monkeypatch.setattr("loanreview.harness.flow_runner.run_flow", crash)
        else:
            monkeypatch.setattr(module, "run_case", crash)
        operation = module.evaluate_cases(cases=["dev-001"], mode=mode, settings=configured_settings(),
                                          out_dir=tmp_path, execute_models=True)
    monkeypatch.setattr(module, "McpProcess", FakeProcess)
    path, report = await operation
    row = report["cases"][0]
    assert row["run"]["status"] == "failed" and row["run"]["model_executed"]
    assert (row["run"]["tokens_in"], row["run"]["tokens_out"]) == (17, 9)
    assert row["run"]["context_sha256"] and row["run"]["tool_models_enabled"] is False
    assert report["execution"] == "actual_sdk"
    assert read_events(row["run"]["trajectory"])[0]["kind"] == "model_call"
    state_files = list(path.parent.rglob("final_state.json"))
    assert any(json.loads(p.read_text()).get("case_id") == row["run"]["case_id"] for p in state_files)
    if mode == "evolution":
        assert all(r["run"]["status"] == "not_run" and not r["run"]["model_executed"]
                   for r in report["cases"][1:])


@pytest.mark.parametrize("phase", ["startup", "cleanup"])
async def test_evolution_outer_failure_is_failed_attempt_not_all_not_run(tmp_path, monkeypatch, phase):
    module = importlib.import_module("evals.evolution_agents")
    monkeypatch.setattr(FakeProcess, "fail_start", phase == "startup")
    monkeypatch.setattr(FakeProcess, "fail_close", phase == "cleanup")
    monkeypatch.setattr(module, "McpProcess", FakeProcess)
    async def returned(case_dir, *, repo, out_dir, **kwargs):
        return materialize(repo, case_dir, out_dir)
    monkeypatch.setattr(module, "run_case", returned)
    _, report = await module.evaluate_evolution(settings=configured_settings(), out_dir=tmp_path, execute_models=True)
    failed = report["cases"][0 if phase == "startup" else -1]["run"]
    assert failed["status"] == "failed"
    if phase == "cleanup":
        assert failed["tokens_in"] == 17 and failed["model_executed"]
    else:
        assert report["execution"] == "attempted_failed" and failed.get("tokens_in") is None


def test_business_context_strict_idempotent_and_before_run_only(tmp_path):
    repo = repository_for(tmp_path / "home", ROOT / "data/v2")
    cid = open_agent_case(repo, ROOT / "data/v2/dev/dev-001")
    context = parse_context({"synthetic": True, "entrusted_payment_threshold": "500000.00",
                             "allow_invoice_deferral": True, "invoice_registry": [
                                 {"invoice_no": "historical-invoice", "case_id": "historical-case",
                                  "amount_with_tax": "600000.00"}]})
    apply_context(repo, context, case_id=cid)
    apply_context(repo, context, case_id=cid)
    with Session(repo.engine) as session:
        stored = session.get(InvoiceRow, "historical-invoice")
        assert stored.case_id == "historical-case" and Decimal(stored.amount) == 600000
        facts = CaseFacts.model_validate_json(session.get(CaseRow, cid).facts_json)
        assert facts.entrusted_payment_threshold == 500000 and facts.allow_invoice_deferral
        assert facts.invoice_registry[0].case_id == "historical-case"
    conflict = context.model_copy(deep=True)
    conflict.invoice_registry[0].case_id = "another"
    with pytest.raises(ValueError, match="冲突"):
        apply_context(repo, conflict, case_id=cid)
    begin_agent_run(repo, cid)
    with pytest.raises(ValueError, match="从未开始"):
        apply_context(repo, context, case_id=cid)
    with pytest.raises(ValidationError):
        parse_context({"synthetic": True, "expected_verdict": "pass"})
    with pytest.raises(ValidationError):
        parse_context({"synthetic": True, "allow_invoice_deferral": "true"})
    assert load_context(tmp_path)[1] is None
    repo.engine.dispose()


def test_recovery_cannot_borrow_prior_or_unrelated_shared_run(tmp_path):
    repo = repository_for(tmp_path / "home", ROOT / "data/v2")
    database = tmp_path / "home/review.db"
    result = materialize(repo, ROOT / "data/v2/dev/dev-001", tmp_path / "old")
    assert run_ids(database) == {result.run_id}
    assert recovery(tmp_path / "new", database).get("run_id") is None
    assert recovery(tmp_path / "old", tmp_path / "another.db", isolated=True).get("run_id") is None
    assert recovery(tmp_path / "old", database, exclude_run_ids={result.run_id}).get("run_id") is None
    assert recovery(tmp_path / "missing", tmp_path / "missing.db")["model_executed"] is False
    assert not (tmp_path / "missing.db").exists()
    repo.engine.dispose()


async def test_local_cleanup_error_preserves_returned_run(tmp_path, monkeypatch):
    runner = importlib.import_module("loanreview.harness.run_case")
    settings = configured_settings()
    repo = repository_for(tmp_path / "home", ROOT / "data/v2")
    monkeypatch.setattr("loanreview.mcp_server.__main__.runtime_settings", lambda: repo.settings)
    monkeypatch.setattr(FakeProcess, "fail_start", False)
    monkeypatch.setattr(FakeProcess, "fail_close", True)
    monkeypatch.setattr("loanreview.harness.mcp_proc.McpProcess", FakeProcess)
    async def returned(case_dir, *, repo, out_dir, **kwargs):
        return materialize(repo, case_dir, out_dir)
    monkeypatch.setattr(runner, "run_case", returned)
    result = await runner.run_local_case(ROOT / "data/v2/dev/dev-001", out_dir=tmp_path / "output", settings=settings)
    assert result.status == "failed" and result.model_executed and result.tokens_in == 17 and result.tokens_out == 9
    repo.engine.dispose()
