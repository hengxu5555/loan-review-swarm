import asyncio
import hashlib
import json
import sqlite3

import pytest
from sqlmodel import Session

from evals.artifacts import ROOT, require_development_path
from evals.export_state import export_state
from evals.run import evaluate_cases, repository_for
from evals.run_agent import evaluate_agent, role_observations
from evals.run_rules_only import run_rules_only
from evals.tool_choice import grade_choice, run_tool_choice
from loanreview.harness.settings import Settings
from loanreview.store.agent_store import begin_agent_run, issue_agent_tokens, open_agent_case
from loanreview.store.models import FindingRow, HumanQueueRow


def offline_settings():
    alias = {"provider": "OpenAI", "api_base": "https://invalid.invalid/v1", "api_key": "", "model": "offline"}
    return Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias)


def deny(*args, **kwargs):
    raise AssertionError("this offline boundary must not start model/MCP transport")


def test_export_is_read_only_current_chain_case_scoped_and_never_exports_grants(tmp_path):
    home = tmp_path / "isolated"
    repo = repository_for(home, ROOT / "data/v2")
    case_id = open_agent_case(repo, ROOT / "data/v2/dev/dev-003")
    run = begin_agent_run(repo, case_id)
    tokens = issue_agent_tokens(repo, run.run_id)
    old = {"finding_id": "old", "check_id": "C-USE-001", "subject_key": "case", "status": "needs_human"}
    new = {**old, "finding_id": "new", "status": "pass", "supersedes": "old"}
    with Session(repo.engine) as session:
        for value in (old, new):
            session.add(
                FindingRow(
                    finding_id=value["finding_id"],
                    case_id=case_id,
                    check_id=value["check_id"],
                    subject_key="case",
                    run_id=run.run_id,
                    supersedes=value.get("supersedes"),
                    payload=json.dumps(value),
                )
            )
        session.add(
            HumanQueueRow(id="pending", case_id=case_id, check_id="C-USE-001", subject_key="case", reason="核实")
        )
        session.add(
            HumanQueueRow(
                id="resolved",
                case_id=case_id,
                check_id="C-USE-002",
                subject_key="case",
                reason="已核实",
                resolved_by="decision",
            )
        )
        session.commit()
    repo.engine.dispose()
    db = home / "review.db"
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    state = export_state(db, case_id, tmp_path / "final_state.json")
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before
    assert [item["finding_id"] for item in state["findings"]] == ["new"]
    assert len(state["finding_history"]) == 2
    assert [item["id"] for item in state["pending"]] == ["pending"]
    serialized = json.dumps(state)
    assert "token_hash" not in serialized and "tool_confirmations" not in serialized
    assert all(
        token not in serialized and hashlib.sha256(token.encode()).hexdigest() not in serialized
        for token in tokens.values()
    )
    assert state["fields"] == [] and state["decisions"] == []


def test_export_does_not_create_missing_database_or_read_sealed_path(tmp_path):
    missing = tmp_path / "missing.sqlite"
    with pytest.raises(FileNotFoundError):
        export_state(missing, "case")
    assert not missing.exists()
    with pytest.raises(ValueError, match="封存"):
        require_development_path(tmp_path / "test" / "never-opened")
    assert not (tmp_path / "test").exists()


def test_no_model_team_repeat_report_keeps_metrics_unknown_and_does_not_start_mcp(tmp_path, monkeypatch):
    monkeypatch.setattr("loanreview.harness.mcp_proc.McpProcess.__aenter__", deny)
    monkeypatch.setattr("loanreview.llm.structured.StructuredClient.call", deny)
    path, report = asyncio.run(
        evaluate_cases(
            data_root=ROOT / "data/v2",
            cases=["dev-001", "dev-002"],
            repeat=2,
            settings=offline_settings(),
            out_dir=tmp_path,
            execute_models=True,
        )
    )
    assert path.is_file() and len(report["cases"]) == 4
    assert report["execution"] == "not_run" and report["gate"]["exit_code"] == 2
    assert report["summary"]["verdict_accuracy"]["mean"] is None
    assert report["summary"]["tokens_in"]["mean"] is None
    assert len(list(path.parent.glob("*/repeat-*/final_state.json"))) == 4


def test_single_no_model_does_not_seed_and_seed_audit_is_not_member_work(tmp_path, monkeypatch):
    monkeypatch.setattr("loanreview.harness.mcp_proc.McpProcess.__aenter__", deny)
    path, report = asyncio.run(
        evaluate_agent(
            "contract_reviewer",
            cases_root=ROOT / "evals/cases/agent",
            settings=offline_settings(),
            out_dir=tmp_path,
            execute_models=True,
        )
    )
    assert report["execution"] == "not_run" and report["gate"]["exit_code"] == 2
    assert all(item["passed"] is None for row in report["cases"] for item in row["expectations"])
    assert not list(path.parent.rglob("review.db"))
    state = {
        "audits": [
            {"actor": "contract_reviewer", "at": "2026-01-01T00:00:00"},
            {"actor": "contract_reviewer", "at": "2026-01-01T00:00:02"},
            {"actor": "doc_clerk", "at": "2026-01-01T00:00:03"},
        ]
    }
    filtered = role_observations(state, [{"kind": "single_started", "at": "2026-01-01T00:00:01"}], "contract_reviewer")
    assert len(filtered["audits"]) == 1
    assert len(state["audits"]) == 3
    assert role_observations(state, [], "contract_reviewer")["audits"] is None


def test_rules_truth_requires_opt_in_and_writes_only_isolated_evaluation_table(tmp_path, monkeypatch):
    monkeypatch.setattr("loanreview.llm.structured.StructuredClient.call", deny)
    with pytest.raises(ValueError, match="truth-mode"):
        run_rules_only(data_root=tmp_path / "absent", out_dir=tmp_path)
    path, report = run_rules_only(data_root=ROOT / "data/v2", cases=["dev-003"], out_dir=tmp_path, truth_mode=True)
    with sqlite3.connect(path.parent / "evaluation_truth.sqlite") as connection:
        tables = {item[0] for item in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert tables == {"evaluation_truth"}
    assert report["cases"][0]["run"]["model_executed"] is False
    assert report["summary"]["digital_field_accuracy"]["mean"] is None
    assert report["summary"]["tokens_in"]["sum"] == 0


def test_fifty_tool_cases_validate_but_do_not_claim_model_accuracy(tmp_path, monkeypatch):
    monkeypatch.setattr("loanreview.llm.structured.StructuredClient.call", deny)
    _, report = run_tool_choice(cases_dir=ROOT / "evals/cases/tool_use", out_dir=tmp_path, settings=offline_settings())
    assert report["static_validation"] == {"cases": 50, "tools": 25, "schema_valid": True, "is_model_metric": False}
    assert report["summary"]["tool_choice_accuracy"]["mean"] is None and report["gate"]["exit_code"] == 2
    case = {"role": "doc_clerk", "expected_tool": "case_overview", "expected_arguments": {"case_id": "case"}}
    assert grade_choice(case, {"tool": "case_overview", "arguments": {"case_id": "case"}})["correct"]
    assert not grade_choice(case, {"tool": "case_overview", "arguments": {"case_id": "another"}})["correct"]
    assert not grade_choice(
        case, {"tool": "report_finalize", "arguments": {"case_id": "case", "actor": "chief_reviewer"}}
    )["correct"]


def test_evolution_without_models_does_not_open_shared_store_or_invent_decline(tmp_path, monkeypatch):
    from evals.evolution_agents import evaluate_evolution

    monkeypatch.setattr("loanreview.harness.mcp_proc.McpProcess.__aenter__", deny)
    monkeypatch.setattr("evals.evolution_agents.run_case", deny)
    path, report = asyncio.run(
        evaluate_evolution(
            data_root=ROOT / "data/v2", out_dir=tmp_path, settings=offline_settings(), execute_models=True
        )
    )
    assert len(report["cases"]) == 6 and report["gate"]["exit_code"] == 2
    assert report["manual_trajectory"]["per_case"] == [None] * 6
    assert report["manual_trajectory"]["first_minus_last"] is None
    assert report["summary"]["evolution_policy_hits"]["mean"] is None
    assert all(row["policies_before"] is None and row["policies_after"] is None for row in report["cases"])
    assert not list(path.parent.rglob("review.db"))


def test_evolution_trap_only_counts_actual_policy_releases():
    from evals.evolution_agents import evolution_metrics

    state = {
        "human_queue": [{"id": "one", "resolved_by": "d"}],
        "policy_hits": [{"id": "hit"}],
        "findings": [{"check_id": "C-USE-002", "status": "pass", "policy_refs": ["P1"]}],
    }
    metrics = evolution_metrics(state, "evolution-005")
    assert metrics["evolution_manual_items"]["value"] == 1
    assert metrics["evolution_policy_false_releases"]["value"] == 1
    state["findings"][0]["policy_refs"] = []
    assert evolution_metrics(state, "evolution-005")["evolution_policy_false_releases"]["value"] == 0
    assert evolution_metrics(None, "evolution-005")["evolution_manual_items"]["value"] is None
