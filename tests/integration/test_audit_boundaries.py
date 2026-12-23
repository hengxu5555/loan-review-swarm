"""Regression coverage for the independently reproduced Swarm audit boundaries.

Only synthetic development materials are used. Every database and altered PDF
package lives under pytest's temporary directory; no model or SDK is invoked.
"""

import shutil
from pathlib import Path

import pytest
from sqlmodel import Session, select

from loanreview.config import Settings
from loanreview.ingest.loader import load_case_bundle
from loanreview.mcp_server.guards import MEMBERS
from loanreview.mcp_server.service import ReviewTools
from loanreview.review.engine import evaluate_facts
from loanreview.rules import registry
from loanreview.schemas import CheckKind, DocType, FindingStatus
from loanreview.store.db import transaction
from loanreview.store.models import CaseRow, HumanQueueRow, RunRow, SwarmGrantRow
from loanreview.store.repository import Repository
from loanreview.store.swarm_store import resolve, routed, stage_repository


def _prepare(repository: Repository, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("loanreview.swarm.runner.is_available", lambda settings: True)
    monkeypatch.setattr(repository.settings, "llm_enabled", False)
    run = repository.begin_run("dev-001", "swarm")
    tokens = repository.issue_swarm_tokens(run.run_id, sorted(MEMBERS))
    return run, tokens


def _tools(repository: Repository, tokens: dict[str, str], actor: str) -> ReviewTools:
    principal = resolve(repository, tokens[actor])
    assert principal is not None
    return ReviewTools(routed(repository, principal), principal, audit_repo=repository)


def _run_every_check(repository: Repository, tokens: dict[str, str], *, skip: tuple[str, ...] = ()) -> None:
    # Resolve material bindings before C-APR-002 so this helper does not depend
    # on the separate cache-ordering regression being fixed.
    specs = sorted(
        registry.all_specs().items(),
        key=lambda item: (item[1].kind != CheckKind.DETERMINISTIC, item[0]),
    )
    for check_id, spec in specs:
        if check_id in skip:
            continue
        _tools(repository, tokens, spec.owner_role).rules_run(
            "dev-001", spec.owner_role, [check_id], semantic=spec.kind != CheckKind.DETERMINISTIC
        )


@pytest.mark.parametrize(
    "change",
    [
        {"required_doc_types": [DocType.LOAN_CONTRACT]},
        {"category": "other"},
        {"parse_confidence": 1.0},
    ],
    ids=["replace-required-material", "hide-condition-category", "rewrite-trusted-confidence"],
)
def test_conditions_save_rejects_changes_to_verified_semantics(repository, monkeypatch, change):
    run, tokens = _prepare(repository, monkeypatch)
    tools = _tools(repository, tokens, "condition_analyst")
    original = tools.repo.facts("dev-001").approval_conditions
    assert original[0].required_doc_types == [DocType.BOARD_RESOLUTION]
    assert original[0].category == "documents"
    assert all(getattr(original[0], field) != value for field, value in change.items())
    altered = [original[0].model_copy(update=change), *original[1:]]

    with pytest.raises(ValueError):
        tools.conditions_save("dev-001", "condition_analyst", altered)

    assert stage_repository(repository, run.run_id).facts("dev-001").approval_conditions == original
    assert repository.facts("dev-001").approval_conditions == original
    assert repository.findings("dev-001") == []


@pytest.mark.parametrize("lower_confidence", [False, True])
def test_verified_conditions_can_be_saved_without_weakening_requirements(repository, monkeypatch, lower_confidence):
    _, tokens = _prepare(repository, monkeypatch)
    tools = _tools(repository, tokens, "condition_analyst")
    conditions = tools.repo.facts("dev-001").approval_conditions
    if lower_confidence:
        conditions[0].parse_confidence = 0.25
    assert tools.conditions_save("dev-001", "condition_analyst", conditions) == {"count": len(conditions)}
    docs = _tools(repository, tokens, "completeness_reviewer").rules_run(
        "dev-001", "completeness_reviewer", ["C-DOC-002"]
    )
    assert docs["findings"][0]["status"] == ("needs_human" if lower_confidence else "pass")


def test_condition_recheck_updates_after_bound_document_result(repository, monkeypatch):
    _, tokens = _prepare(repository, monkeypatch)
    conditions = _tools(repository, tokens, "condition_analyst")
    first = conditions.rules_run("dev-001", "condition_analyst", ["C-APR-002"], semantic=True)
    assert first["findings"][0]["status"] == "needs_human"

    docs = _tools(repository, tokens, "completeness_reviewer").rules_run(
        "dev-001", "completeness_reviewer", ["C-DOC-002"]
    )
    assert docs["findings"][0]["status"] == "pass"
    refreshed = conditions.rules_run("dev-001", "condition_analyst", ["C-APR-002"], semantic=True)

    assert refreshed["findings"][0]["status"] == "pass"
    assert refreshed["findings"][0]["supersedes"] == first["findings"][0]["finding_id"]
    current = [f for f in conditions.repo.findings("dev-001") if f.check_id == "C-APR-002"]
    assert len(current) == 1 and current[0].status == FindingStatus.PASS
    assert repository.findings("dev-001") == []


def test_complete_refreshes_pending_condition_and_preserves_history(repository, monkeypatch):
    run, tokens = _prepare(repository, monkeypatch)
    conditions = _tools(repository, tokens, "condition_analyst")
    first = conditions.rules_run("dev-001", "condition_analyst", ["C-APR-002"], semantic=True)["findings"][0]
    assert first["status"] == "needs_human"
    _run_every_check(repository, tokens, skip=("C-APR-002",))
    staged = [f for f in conditions.repo.findings("dev-001") if f.check_id == "C-APR-002"]
    assert len(staged) == 1 and staged[0].finding_id == first["finding_id"]
    assert staged[0].status == FindingStatus.NEEDS_HUMAN

    repository.complete_swarm_run(run.run_id)

    current = [f for f in repository.findings("dev-001") if f.check_id == "C-APR-002"]
    assert len(current) == 1 and current[0].status == FindingStatus.PASS
    assert current[0].supersedes == first["finding_id"]
    history = {f.finding_id: f for f in repository.findings("dev-001", current=False)}
    assert history[first["finding_id"]].status == FindingStatus.NEEDS_HUMAN
    assert current[0].finding_id in history
    with Session(conditions.repo.engine) as session:
        assert session.get(CaseRow, "dev-001").status == "decided"


def test_complete_preserves_explicit_condition_escalation_and_human_queue(repository, monkeypatch):
    run, tokens = _prepare(repository, monkeypatch)
    conditions = _tools(repository, tokens, "condition_analyst")
    first = conditions.rules_run("dev-001", "condition_analyst", ["C-APR-002"], semantic=True)["findings"][0]
    reason = "模拟复核发现条件解释仍需审核员确认"
    escalated = conditions.escalate(first["finding_id"], "condition_analyst", reason)
    _run_every_check(repository, tokens, skip=("C-APR-002",))
    with Session(conditions.repo.engine) as session:
        queued = session.exec(select(HumanQueueRow).where(HumanQueueRow.case_id == "dev-001")).all()
        assert len(queued) == 1 and queued[0].resolved_by is None
        queue_id = queued[0].id

    repository.complete_swarm_run(run.run_id)

    current = [f for f in repository.findings("dev-001") if f.check_id == "C-APR-002"]
    assert len(current) == 1 and current[0].finding_id == escalated.finding_id
    assert current[0].status == FindingStatus.NEEDS_HUMAN
    with Session(repository.engine) as session:
        queue = session.get(HumanQueueRow, queue_id)
        assert queue is not None and queue.resolved_by is None
        assert queue.reason == reason and queue.subject_key == escalated.subject_key
    assert repository.detail("dev-001").case.status == "awaiting_human"
    with pytest.raises(ValueError):
        repository.finalize("dev-001")


def test_restart_revokes_completed_run_tokens_without_discarding_review(repository, monkeypatch):
    run, tokens = _prepare(repository, monkeypatch)
    _run_every_check(repository, tokens)
    repository.complete_swarm_run(run.run_id)
    findings = repository.findings("dev-001")
    report = repository.report("dev-001")
    status = repository.detail("dev-001").case.status
    assert resolve(repository, tokens["payment_reviewer"]) is not None

    restarted = Repository(repository.settings)
    restarted.recover_interrupted_runs()

    assert all(resolve(restarted, token) is None for token in tokens.values())
    with Session(restarted.engine) as session:
        grants = session.exec(select(SwarmGrantRow).where(SwarmGrantRow.run_id == run.run_id)).all()
        assert len(grants) == len(MEMBERS) and all(grant.revoked for grant in grants)
        assert session.get(RunRow, run.run_id).status == "completed"
    assert restarted.findings("dev-001") == findings
    assert restarted.report("dev-001") == report
    assert restarted.detail("dev-001").case.status == status


def test_complete_revalidates_staged_conditions_before_atomic_merge(tmp_path: Path, monkeypatch):
    source = tmp_path / "materials"
    shutil.copytree(Path("data/dev/dev-001/docs"), source / "docs")
    shutil.copy2(Path("data/dev/dev-001/case.json"), source / "case.json")
    original_bundle = load_case_bundle(source, "dev-001")
    resolutions = [doc for doc in original_bundle.documents if doc.doc_type == DocType.BOARD_RESOLUTION]
    assert resolutions
    for document in resolutions:
        (source / "docs" / document.file_name).unlink()
    repository = Repository(
        Settings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/review.db",
            var_dir=tmp_path / "var",
            llm_enabled=False,
            entrusted_payment_threshold="500000",
        )
    )
    repository.import_case(load_case_bundle(source, "dev-001"), source)
    original = repository.facts("dev-001")
    initial = [f for f in evaluate_facts(original) if f.check_id == "C-DOC-002"]
    assert initial and all(f.status == FindingStatus.FAIL for f in initial)
    run, tokens = _prepare(repository, monkeypatch)
    stage = stage_repository(repository, run.run_id)
    altered = stage.facts("dev-001")
    altered.approval_conditions[0].required_doc_types = [DocType.LOAN_CONTRACT]
    # Simulate a staging writer bypassing the MCP validation. The final commit
    # is an independent trust boundary and must reject this semantic change.
    with transaction(stage.engine) as session:
        row = session.get(CaseRow, "dev-001")
        assert row is not None
        row.facts_json = altered.model_dump_json()
        session.add(row)
    _run_every_check(repository, tokens)
    staged = [f for f in stage.findings("dev-001") if f.check_id in {"C-DOC-002", "C-APR-002"}]
    assert {f.check_id for f in staged} == {"C-DOC-002", "C-APR-002"}
    assert all(f.status == FindingStatus.PASS for f in staged)

    with pytest.raises(ValueError):
        repository.complete_swarm_run(run.run_id)

    assert repository.facts("dev-001") == original
    assert repository.findings("dev-001") == []
    assert repository.detail("dev-001").case.status == "reviewing"
    with Session(repository.engine) as session:
        assert session.get(RunRow, run.run_id).status == "running"
