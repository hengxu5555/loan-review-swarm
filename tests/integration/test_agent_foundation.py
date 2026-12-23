"""TL-R1.1 TL-R1.2 TL-R1.3 ORC-R3.3 ORC-R4.3: no model services used."""

import hashlib
from pathlib import Path

import pytest
from sqlmodel import Session, select

from loanreview.config import Settings
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.confirmations import consume_tool_confirmation, issue_tool_confirmation
from loanreview.mcp_server.envelope import AgentToolError
from loanreview.schemas import DocType
from loanreview.store.agent_models import AgentGrantRow
from loanreview.store.agent_store import (
    begin_agent_run,
    issue_agent_tokens,
    open_agent_case,
    resolve_agent_token,
    revoke_agent_tokens,
)
from loanreview.store.repository import Repository


@pytest.fixture
def agent_repository(tmp_path):
    return Repository(
        Settings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/agent.db",
            var_dir=tmp_path / "var",
            data_dir=Path("data"),
            llm_enabled=False,
        )
    )


def test_registration_has_no_extracted_facts_and_is_idempotent(agent_repository):
    repo = agent_repository
    case_id = open_agent_case(repo, "data/dev/dev-001")
    assert open_agent_case(repo, "data/dev/dev-001") == case_id
    facts = repo.facts(case_id)
    assert facts.approval is None and not facts.loan_contracts and not facts.invoices
    assert facts.documents and all(d.doc_type == DocType.OTHER for d in facts.documents)
    with pytest.raises(AgentToolError, match="基准日"):
        open_agent_case(repo, "data/dev/dev-001", "2000-01-01")
    with pytest.raises(AgentToolError, match="允许范围"):
        open_agent_case(repo, repo.settings.var_dir)
    with pytest.raises(AgentToolError, match="绑定"):
        open_agent_case(repo, "data/dev/dev-002", expected_case_id=case_id)
    assert len(repo.list_cases()) == 1


def test_six_role_grants_are_scoped_hashed_and_revocable(agent_repository):
    repo = agent_repository
    case_id = open_agent_case(repo, "data/dev/dev-001")
    run = begin_agent_run(repo, case_id)
    assert begin_agent_run(repo, case_id).run_id == run.run_id
    tokens = issue_agent_tokens(repo, run.run_id)
    assert len(tokens) == len(set(tokens.values())) == 6
    assert resolve_agent_token(repo, tokens["doc_clerk"]) == AgentPrincipal("doc_clerk", case_id, run.run_id)
    with Session(repo.engine) as session:
        assert {r.token_hash for r in session.exec(select(AgentGrantRow)).all()} == {
            hashlib.sha256(t.encode()).hexdigest() for t in tokens.values()
        }
    revoke_agent_tokens(repo, run.run_id)
    assert all(resolve_agent_token(repo, token) is None for token in tokens.values())


def test_human_approval_binds_exact_call_and_cannot_replay(agent_repository):
    repo = agent_repository
    case_id = open_agent_case(repo, "data/dev/dev-001")
    run = begin_agent_run(repo, case_id)
    principal = AgentPrincipal("chief_reviewer", case_id, run.run_id)
    args = {"case_id": case_id, "actor": "chief_reviewer"}
    nonce = issue_tool_confirmation(
        repo, principal, "report_finalize", args, "explicit-human-interrupt-1", "本地测试人审"
    )
    with pytest.raises(AgentToolError):
        consume_tool_confirmation(repo, nonce, principal, "report_finalize", {**args, "case_id": "foreign"})
    assert consume_tool_confirmation(repo, nonce, principal, "report_finalize", args).reviewer == "本地测试人审"
    with pytest.raises(AgentToolError):
        consume_tool_confirmation(repo, nonce, principal, "report_finalize", args)
    with pytest.raises(ValueError, match="再次签发"):
        issue_tool_confirmation(repo, principal, "report_finalize", args, "explicit-human-interrupt-1")


def test_interaction_ids_are_scoped_to_runs_and_resource_changes_invalidate(agent_repository):
    from loanreview.mcp_server.confirmations import snapshot_tool_confirmation
    from loanreview.store.db import transaction
    from loanreview.store.models import CaseRow

    repo = agent_repository
    for path in ("data/dev/dev-001", "data/dev/dev-002"):
        case = open_agent_case(repo, path)
        run = begin_agent_run(repo, case)
        principal = AgentPrincipal("chief_reviewer", case, run.run_id)
        args = {"case_id": case, "actor": "chief_reviewer"}
        snapshot = snapshot_tool_confirmation(repo, principal, "report_finalize", args)
        nonce = issue_tool_confirmation(
            repo, principal, "report_finalize", args, "call-1", expected_resource_sha=snapshot
        )
        with transaction(repo.engine) as session:
            row = session.get(CaseRow, case)
            row.report_json = '{"changed":"after human viewed it"}'
            session.add(row)
        with pytest.raises(AgentToolError, match="资源已更新"):
            consume_tool_confirmation(repo, nonce, principal, "report_finalize", args)
        with pytest.raises(ValueError, match="资源已更新"):
            issue_tool_confirmation(repo, principal, "report_finalize", args, "call-2", expected_resource_sha=snapshot)


def test_policy_approval_is_bound_to_version_content(agent_repository):
    from loanreview.mcp_server.confirmations import snapshot_tool_confirmation
    from loanreview.store.db import transaction
    from loanreview.store.models import PolicyRow

    repo = agent_repository
    case = open_agent_case(repo, "data/dev/dev-001")
    run = begin_agent_run(repo, case)
    principal = AgentPrincipal("chief_reviewer", case, run.run_id)
    args = {"policy_id": "P-test", "actor": "chief_reviewer"}
    with transaction(repo.engine) as session:
        session.add(PolicyRow(policy_id="P-test", version=1, status="proposed", payload='{"v":1}'))
    snapshot = snapshot_tool_confirmation(repo, principal, "policy_activate", args)
    nonce = issue_tool_confirmation(
        repo, principal, "policy_activate", args, "policy-1", expected_resource_sha=snapshot
    )
    with transaction(repo.engine) as session:
        session.add(PolicyRow(policy_id="P-test", version=2, status="proposed", payload='{"v":2}'))
    with pytest.raises(AgentToolError, match="资源已更新"):
        consume_tool_confirmation(repo, nonce, principal, "policy_activate", args)
    with pytest.raises(ValueError, match="资源已更新"):
        issue_tool_confirmation(repo, principal, "policy_activate", args, "policy-2", expected_resource_sha=snapshot)


def test_decision_confirmation_refuses_superseded_full_or_short_reference(agent_repository):
    from loanreview.schemas import Finding, FindingStatus, Producer, Severity
    from loanreview.store.db import transaction
    from loanreview.store.models import FindingRow

    repo = agent_repository
    case = open_agent_case(repo, "data/dev/dev-001")
    run = begin_agent_run(repo, case)
    principal = AgentPrincipal("chief_reviewer", case, run.run_id)
    finding = Finding(
        case_id=case,
        check_id="C-USE-001",
        status=FindingStatus.NEEDS_HUMAN,
        severity=Severity.MAJOR,
        title="用途需核验",
        message="测试",
        producer=Producer(kind="semantic", name="payment_reviewer"),
    )

    def save(item):
        with transaction(repo.engine) as session:
            session.add(
                FindingRow(
                    finding_id=item.finding_id,
                    case_id=case,
                    check_id=item.check_id,
                    subject_key=item.subject_key,
                    run_id=run.run_id,
                    supersedes=item.supersedes,
                    payload=item.model_dump_json(),
                )
            )

    save(finding)
    args = {"case_id": case, "actor": "chief_reviewer", "finding_id": "F" + finding.finding_id[:8]}
    nonce = issue_tool_confirmation(repo, principal, "decision_record", args, "decision-1")
    updated = Finding(
        case_id=case,
        check_id=finding.check_id,
        status=FindingStatus.NEEDS_HUMAN,
        severity=Severity.MAJOR,
        title="用途已更正需重新核验",
        message="测试更新",
        producer=Producer(kind="semantic", name="payment_reviewer"),
        supersedes=finding.finding_id,
    )
    save(updated)
    with pytest.raises(AgentToolError):
        consume_tool_confirmation(repo, nonce, principal, "decision_record", args)
    with pytest.raises(AgentToolError):
        issue_tool_confirmation(
            repo, principal, "decision_record", {**args, "finding_id": finding.finding_id}, "decision-2"
        )


@pytest.mark.parametrize("tool", ["decision_record", "policy_activate", "report_finalize"])
@pytest.mark.parametrize("mutation", ["agent_field", "classification"])
def test_all_asks_bind_agent_fields_and_classification_before_issue_and_consume(agent_repository, tool, mutation):
    import json

    from loanreview.fields.store import FieldValueRow
    from loanreview.mcp_server.confirmations import snapshot_tool_confirmation
    from loanreview.schemas import Finding, FindingStatus, Producer, Severity
    from loanreview.store.db import transaction
    from loanreview.store.models import DocumentRow, FindingRow, PolicyRow

    repo = agent_repository
    case = open_agent_case(repo, "data/dev/dev-001")
    run = begin_agent_run(repo, case)
    principal = AgentPrincipal("chief_reviewer", case, run.run_id)
    finding = Finding(
        case_id=case,
        check_id="C-USE-001",
        status=FindingStatus.NEEDS_HUMAN,
        severity=Severity.MAJOR,
        title="用途待核",
        message="测试",
        producer=Producer(kind="semantic", name="payment_reviewer"),
    )
    with transaction(repo.engine) as session:
        session.add(
            FindingRow(
                finding_id=finding.finding_id,
                case_id=case,
                check_id=finding.check_id,
                subject_key=finding.subject_key,
                run_id=run.run_id,
                payload=finding.model_dump_json(),
            )
        )
        session.add(PolicyRow(policy_id="P-fields", version=1, status="proposed", payload='{"v":1}'))
    args = {"case_id": case, "actor": "chief_reviewer"}
    if tool == "policy_activate":
        args["policy_id"] = "P-fields"
    if tool == "decision_record":
        args["finding_id"] = finding.finding_id
    snapshot = snapshot_tool_confirmation(repo, principal, tool, args)
    nonce = issue_tool_confirmation(repo, principal, tool, args, "before-edit", expected_resource_sha=snapshot)
    # Only mutate the agent source of truth. Legacy facts_json/fields_json and
    # current findings intentionally stay unchanged to expose stale snapshots.
    with transaction(repo.engine) as session:
        doc = session.exec(select(DocumentRow).where(DocumentRow.case_id == case)).first()
        if mutation == "agent_field":
            session.add(
                FieldValueRow(
                    case_id=case,
                    doc_id=doc.doc_id,
                    key="borrower_name",
                    payload='{"value":"已更正的模拟企业","revision":2}',
                )
            )
        else:
            payload = json.loads(doc.payload)
            payload["doc_type"] = "invoice"
            doc.payload = json.dumps(payload, ensure_ascii=False)
            session.add(doc)
    with pytest.raises(ValueError, match="资源已更新"):
        issue_tool_confirmation(repo, principal, tool, args, "after-edit", expected_resource_sha=snapshot)
    with pytest.raises(AgentToolError, match="资源已更新"):
        consume_tool_confirmation(repo, nonce, principal, tool, args)
