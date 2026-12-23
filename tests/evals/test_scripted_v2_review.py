"""Real local tools and one-use approvals; oracle inputs are explicitly synthetic."""

import asyncio
import json
import sqlite3

import pytest
from sqlmodel import Session, select

from evals.artifacts import ROOT, load_artifacts
from evals.context import load_context
from evals.run import repository_for
from evals.scripted_v2_review import evaluate_scripted
from evals.scripted_v2_seed import import_staged, mark_repository, oracle_view, seed_staging, sha
from loanreview.harness.seed import seed_case
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.agent_service import AgentReviewService
from loanreview.mcp_server.confirmations import issue_tool_confirmation
from loanreview.mcp_server.guards import Principal
from loanreview.mcp_server.policy_preview import preview_policy
from loanreview.mcp_server.service import ReviewTools
from loanreview.policy.proposer import propose_from_decision
from loanreview.schemas import Finding, HumanDecision, Policy
from loanreview.store.agent_models import AgentGrantRow
from loanreview.store.agent_store import begin_agent_run
from loanreview.store.models import CaseRow, DecisionRow, FindingRow, PolicyRow, RunRow


def no_model(*args, **kwargs):
    pytest.fail("scripted oracle profile must never request a model")


@pytest.fixture(scope="module")
def replay(tmp_path_factory):
    folder = tmp_path_factory.mktemp("scripted-v2-real-tools")
    path, report = asyncio.run(evaluate_scripted(data_root=ROOT / "data/v2", out_dir=folder, truth_mode=True))
    return path, report


def copy_repository(replay, tmp_path):
    path, _report = replay
    target = tmp_path / "copy"
    target.mkdir()
    with sqlite3.connect(path.parent / "shared/review.db") as source, sqlite3.connect(target / "review.db") as dest:
        source.backup(dest)
    return repository_for(target, path.parent / "views")


def test_sequence_has_real_decisions_approved_policies_and_trap_never_passes(replay):
    path, report = replay
    assert report["execution"] == "synthetic_scripted_real_tools"
    assert report["summary"]["verdict_accuracy"]["mean"] == 1
    assert all(row["run"]["model_executed"] is False for row in report["cases"])
    assert report["summary"]["scanned_field_accuracy"]["mean"] is None
    trap = json.loads((path.parent / "evolution-005/final_state.json").read_text())
    finding = next(row for row in trap["findings"] if row["check_id"] == "C-USE-002")
    assert finding["status"] == "fail" and not finding["policy_refs"]
    sixth = json.loads((path.parent / "evolution-006/final_state.json").read_text())
    assert any(row["policy_id"] == "P-0002" for row in sixth["policy_hits"])
    assert report["cases"][-1]["metrics"]["initial_human_items"]["value"] == 1
    with sqlite3.connect(path.parent / "shared/review.db") as db:
        assert db.execute("SELECT count(*) FROM cases").fetchone()[0] == 6
        assert db.execute("SELECT count(*) FROM runs").fetchone()[0] == 6
        assert db.execute("SELECT count(*) FROM policies WHERE status='ACTIVE'").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM tool_confirmations WHERE consumed=0").fetchone()[0] == 0
        assert (
            db.execute("SELECT count(*) FROM agent_tool_calls WHERE tool='decision_record' AND ok=1").fetchone()[0] == 6
        )
    for name in ("evolution-001", "evolution-006"):
        proof = json.loads((path.parent / name / "migration.json").read_text())
        assert proof["copied_findings"] == proof["copied_policies"] == proof["copied_capabilities"] == 0


def test_unpromoted_human_decision_cannot_propose_save_or_activate_old_draft(replay, tmp_path):
    repo = copy_repository(replay, tmp_path)
    with Session(repo.engine) as session:
        row = next(
            row
            for row in session.exec(select(DecisionRow)).all()
            if not HumanDecision.model_validate_json(row.payload).promote_to_policy
        )
        decision = HumanDecision.model_validate_json(row.payload)
        source = Finding.model_validate_json(session.get(FindingRow, row.finding_id).payload)
        run = session.exec(select(RunRow).where(RunRow.case_id == row.case_id)).one()
        candidate = Policy.model_validate_json(session.exec(select(PolicyRow)).first().payload).model_copy(
            update={
                "policy_id": "P-9999",
                "status": "PROPOSED",
                "approved_by": None,
                "approved_at": None,
                "source_decision_ids": [row.decision_id],
            }
        )
    facts = repo.facts(decision.case_id)
    assert propose_from_decision(decision, source, facts, "P-9999") is None
    assert (
        propose_from_decision(decision.model_copy(update={"promote_to_policy": True}), source, facts, "P-9999")
        is not None
    )
    principal = AgentPrincipal("chief_reviewer", decision.case_id, run.run_id)
    result = AgentReviewService(repo).dispatch(
        "policy_propose", {"actor": principal.actor, "decision_id": decision.decision_id}, principal=principal
    )
    assert not result["ok"] and result["error"]["code"] == "E_STATE"
    with pytest.raises(ValueError, match="未授权"):
        ReviewTools(repo, Principal(principal.actor, principal.case_id, principal.run_id)).policy_propose(
            decision.decision_id, principal.actor
        )
    with pytest.raises(ValueError, match="未授权"):
        repo.save_policy(candidate)
    # Simulate a pre-fix persistent draft; even a trusted fresh nonce cannot
    # convert an unauthorized source decision into a permitted policy.
    with Session(repo.engine) as session:
        session.add(
            PolicyRow(policy_id=candidate.policy_id, version=1, status="PROPOSED", payload=candidate.model_dump_json())
        )
        session.commit()
    args = {"actor": principal.actor, "policy_id": candidate.policy_id}
    nonce = issue_tool_confirmation(repo, principal, "policy_activate", args, "explicit-fixture-approval", "测试审核员")
    result = AgentReviewService(repo).dispatch(
        "policy_activate", args, principal=principal, confirmation_nonce=nonce, raw_args=args
    )
    assert not result["ok"] and result["error"]["code"] == "E_STATE"
    with pytest.raises(ValueError, match="未授权"):
        repo.set_policy_status(candidate.policy_id, "ACTIVE", "测试审核员", 1)
    assert next(policy for policy in repo.policies() if policy.policy_id == "P-9999").status == "PROPOSED"


def test_policy_preview_is_read_only_frozen_and_redacts_other_case_content(replay, tmp_path, monkeypatch):
    repo = copy_repository(replay, tmp_path)
    monkeypatch.setattr("loanreview.llm.structured.StructuredClient.call", no_model)
    with Session(repo.engine) as session:
        policy = Policy.model_validate_json(session.exec(select(PolicyRow)).first().payload)
        decision = session.get(DecisionRow, policy.source_decision_ids[0])
        ids = [row.case_id for row in session.exec(select(CaseRow)).all() if row.case_id != decision.case_id]
    with sqlite3.connect(tmp_path / "copy/review.db") as db:
        before = list(db.iterdump())
    preview = preview_policy(repo, policy, current_case_id=decision.case_id)
    with sqlite3.connect(tmp_path / "copy/review.db") as db:
        assert list(db.iterdump()) == before
    assert preview["read_only"] is True and preview["sample_cases"] == 6 and preview["history_cases"] == 5
    assert preview["changed_findings"] >= 1
    assert all(identifier not in json.dumps(preview) for identifier in ids)
    assert len(json.dumps(preview, ensure_ascii=False)) < 2800


def staged(tmp_path):
    source = ROOT / "data/v2/evolution/evolution-001"
    original = load_artifacts(source)
    adapted, proof = oracle_view(source, tmp_path / "views/evolution-001", original)
    context, _ = load_context(source)
    stage = repository_for(tmp_path / "stage", tmp_path / "views")
    cid = seed_staging(stage, tmp_path / "views/evolution-001", adapted, context)
    return source, stage, cid, context, proof


def test_staging_import_rejects_capabilities_and_keeps_normal_seed_fresh_limit(tmp_path, monkeypatch):
    monkeypatch.setattr("loanreview.llm.structured.StructuredClient.call", no_model)
    source, stage, cid, context, proof = staged(tmp_path)
    assert all(sha(source / "docs" / item["file"]) == item["source_sha256"] for item in proof["files"])
    target = repository_for(tmp_path / "target", tmp_path / "views")
    with Session(stage.engine) as session:
        run = session.exec(select(RunRow)).one()
        session.add(
            AgentGrantRow(
                token_hash="explicit-test-hash", run_id=run.run_id, case_id=cid, actor="doc_clerk", expires_at=1
            )
        )
        session.commit()
    with pytest.raises(ValueError, match="授权"):
        import_staged(target, stage, cid, tmp_path / "views/evolution-001", context, tmp_path / "proof.json")
    with Session(target.engine) as session:
        assert not session.exec(select(FindingRow)).all() and not session.exec(select(RunRow)).all()
    altered = load_artifacts(source)["facts"]
    hashes = {item["file"]: item["view_sha256"] for item in proof["files"]}
    for document in altered["documents"]:
        document["sha256"] = hashes[document["file_name"]]
    with pytest.raises(ValueError, match="已有录入"):
        seed_case(
            stage,
            cid,
            {
                "synthetic": True,
                "truth_mode": True,
                "stage": "after_docs",
                "source_case_id": "evolution-001",
                "facts": altered,
            },
        )


def test_stage_import_is_one_time_and_cannot_relabel_an_existing_business_store(tmp_path):
    _source, stage, cid, context, _proof = staged(tmp_path)
    target = repository_for(tmp_path / "target", tmp_path / "views")
    case_id = import_staged(target, stage, cid, tmp_path / "views/evolution-001", context, tmp_path / "proof.json")
    begin_agent_run(target, case_id)
    with pytest.raises(ValueError, match="已经开始运行"):
        import_staged(target, stage, cid, tmp_path / "views/evolution-001", context, tmp_path / "second.json")
    (target.settings.var_dir / "evaluation_profile.json").unlink()
    with pytest.raises(ValueError, match="已有业务库"):
        mark_repository(target)


def test_oracle_view_stops_on_unexpected_render_difference(tmp_path, monkeypatch):
    source = ROOT / "data/v2/evolution/evolution-001"
    artifacts = load_artifacts(source)
    monkeypatch.setattr("evals.scripted_v2_seed.render_document", lambda *args: (999, {}))
    with pytest.raises(ValueError, match="页数"):
        oracle_view(source, tmp_path / "oracle", artifacts)
    assert all(sha(source / "docs" / item["file"]) == item["sha256"] for item in artifacts["manifest"]["files"])
