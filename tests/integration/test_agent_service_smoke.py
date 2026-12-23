"""A scripted officer exercises actual tool boundaries in an isolated database."""

import json
from pathlib import Path

import pytest
from sqlmodel import Session

from loanreview.config import Settings
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.agent_service import AgentReviewService
from loanreview.mcp_server.confirmations import issue_tool_confirmation
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.models import RunRow
from loanreview.store.repository import Repository
from scripts.agent_service_smoke import run_smoke

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def completed_smoke(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
    output = tmp_path_factory.mktemp("six-role-tools")
    return output, run_smoke(ROOT / "data/dev/dev-001", output)


def test_scripted_six_roles_real_tools_and_report(completed_smoke: tuple[Path, dict]) -> None:
    """ORC-R3.3 ORC-R4.3: no-confirmation denials and real 25-tool closure; no model-quality assertion."""
    _, result = completed_smoke
    assert result["tools_exercised"] == 25
    assert len(result["roles"]) == 6
    assert result["model_calls"] == 0
    assert result["materials"]["documents"] == 11
    assert result["materials"]["accepted_fields"] > 0
    assert result["pending_before_scripted_officer"] > 0
    assert result["scripted_decisions"] > 0
    assert result["status"] == "decided"
    assert result["report"]["verdict"] == "approve_after_docs"
    assert Path(result["report"]["markdown_path"]).is_file()


def test_policy_confirmation_case_scope_and_frozen_runs(completed_smoke: tuple[Path, dict]) -> None:
    """ORC-R3.3 ORC-R4.3: actual policy boundaries, with a scripted officer, not model-quality evidence."""
    output, result = completed_smoke
    trace = [json.loads(line) for line in (output / "trajectory.jsonl").read_text().splitlines()]
    activation = [row for row in trace if row["tool"] == "policy_activate"]
    assert len(activation) == 2
    assert activation[0]["ok"] is False and activation[0]["code"] == "E_STATE"
    assert activation[1]["ok"] is True and activation[1]["scripted_human_confirmation"] is True

    repo = Repository(
        Settings(
            _env_file=None,
            data_dir=ROOT / "data",
            var_dir=output / "var",
            db_url=f"sqlite:///{output}/smoke.db",
            lr_allowed_roots=str(ROOT / "data/dev"),
            llm_enabled=False,
            ocr_backend="none",
            demo_seal_detection=False,
        )
    )
    policy = next(item for item in repo.policies(active_only=True) if item.policy_id == result["policy_id"])
    with Session(repo.engine) as session:
        old_run = session.get(RunRow, result["run_id"])
        assert old_run is not None and json.loads(old_run.policy_snapshot) == []

    # A new case/run sees the approved policy; the source run remains frozen.
    other_case = open_agent_case(repo, ROOT / "data/dev/dev-002")
    new_run = begin_agent_run(repo, other_case)
    assert [item["policy_id"] for item in json.loads(new_run.policy_snapshot)] == [policy.policy_id]
    principal = AgentPrincipal("chief_reviewer", other_case, new_run.run_id)
    service = AgentReviewService(repo)
    args = {"actor": principal.actor, "policy_id": policy.policy_id}
    nonce = issue_tool_confirmation(repo, principal, "policy_activate", args, "synthetic-cross-case", "隔离测试审核员")
    denied = service.dispatch("policy_activate", args, principal=principal, confirmation_nonce=nonce, raw_args=args)
    assert denied["ok"] is False and denied["error"]["code"] == "E_ACTOR"
    proposal_args = {"actor": principal.actor, "decision_id": policy.source_decision_ids[0]}
    denied = service.dispatch("policy_propose", proposal_args, principal=principal, raw_args=proposal_args)
    assert denied["ok"] is False and denied["error"]["code"] == "E_ACTOR"
    after = next(item for item in repo.policies() if item.policy_id == policy.policy_id)
    assert (after.version, after.status) == (policy.version, policy.status)
