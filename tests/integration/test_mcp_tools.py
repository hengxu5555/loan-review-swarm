import pytest
from sqlmodel import Session, select

from loanreview.mcp_server.guards import Principal
from loanreview.mcp_server.service import ReviewTools
from loanreview.schemas import ApprovalCondition, Evidence, FindingStatus, Severity
from loanreview.store.models import FindingRow, HumanQueueRow
from loanreview.store.repository import Repository


def tools(repo, actor="payment_reviewer"):
    return ReviewTools(repo, Principal(actor, "dev-001"))


def row_count(repo):
    with Session(repo.engine) as session:
        return len(session.exec(select(FindingRow)).all())


def test_actor_spoof_and_wrong_owner_write_nothing(repository: Repository):
    with pytest.raises(PermissionError):
        tools(repository).rules_run("dev-001", "contract_reviewer", ["C-CON-001"])
    with pytest.raises(PermissionError):
        tools(repository).rules_run("dev-001", "payment_reviewer", ["C-CON-001"])
    assert row_count(repository) == 0


def test_idempotent_calculation_and_annotation_keeps_status(repository: Repository):
    service = tools(repository)
    first = service.rules_run("dev-001", "payment_reviewer", ["C-USE-004"])
    count = row_count(repository)
    second = service.rules_run("dev-001", "payment_reviewer", ["C-USE-004"])
    assert first == second and row_count(repository) == count
    finding = first["findings"][0]
    annotated = service.annotate(finding["finding_id"], "payment_reviewer", "核对原文后保持引擎结论")
    assert annotated.status.value == finding["status"]
    assert annotated.supersedes == finding["finding_id"]


def test_blocker_fail_escalation_preserves_fail(repository: Repository):
    from loanreview.schemas import Finding, Producer
    from loanreview.store.db import transaction
    from loanreview.store.finding_repo import append_finding

    finding = Finding(
        case_id="dev-001",
        check_id="C-USE-004",
        subject_key="payee",
        status=FindingStatus.FAIL,
        severity=Severity.BLOCKER,
        title="不一致",
        message="收款方不一致",
        expected="与交易卖方一致",
        producer=Producer(kind="rule", name="C-USE-004"),
    )
    with transaction(repository.engine) as session:
        append_finding(session, finding, "test")
    changed = tools(repository).escalate(finding.finding_id, "payment_reviewer", "请人工核对不一致的收款信息")
    assert changed.status == FindingStatus.FAIL
    with Session(repository.engine) as session:
        assert len(session.exec(select(HumanQueueRow)).all()) == 1
    assert repository.detail("dev-001").case.pending_count == 1


def test_conditions_reject_foreign_evidence(repository: Repository):
    condition = ApprovalCondition(
        cond_id="dev-001:cond:1",
        text="条件",
        category="documents",
        evidence=Evidence(doc_id="foreign-doc", page=1, text="条件"),
        parse_confidence=0.99,
    )
    with pytest.raises(ValueError):
        tools(repository, "condition_analyst").conditions_save("dev-001", "condition_analyst", [condition])
    assert not repository.facts("dev-001").approval_conditions or all(
        c.evidence.doc_id != "foreign-doc" for c in repository.facts("dev-001").approval_conditions
    )


def test_incomplete_report_or_pending_cannot_be_forced_approve(repository: Repository):
    result = tools(repository, "chief_reviewer").report_draft("dev-001", "chief_reviewer", "建议放款")
    assert result["verdict"] == "escalate"
    with pytest.raises(PermissionError):
        tools(repository).report_draft("dev-001", "chief_reviewer", "建议放款")


def test_server_refuses_empty_or_weak_token(repository: Repository):
    from loanreview.mcp_server.server import create_server

    with pytest.raises(ValueError):
        create_server(repository, {})
    with pytest.raises(ValueError):
        create_server(repository, {"weak": Principal("payment_reviewer", "dev-001")})


def test_http_authentication_and_bound_identity(repository: Repository):
    import json

    from fastapi.testclient import TestClient

    from loanreview.mcp_server.server import create_server

    token = "test-only-transport-capability-00000001"
    server = create_server(repository, {token: Principal("payment_reviewer", "dev-001")})
    app = server.http_app(path="/mcp")
    base = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
    }
    with TestClient(app) as client:
        assert client.post("/mcp", headers=base, json=initialize).status_code == 401
        headers = {**base, "authorization": f"Bearer {token}"}
        response = client.post("/mcp", headers=headers, json=initialize)
        assert response.status_code == 200, response.text
        headers["mcp-session-id"] = response.headers["mcp-session-id"]
        client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        response = client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "rules_run",
                    "arguments": {"case_id": "dev-001", "actor": "contract_reviewer", "check_ids": ["C-CON-001"]},
                },
            },
        )
        data = next(line[6:] for line in response.text.splitlines() if line.startswith("data: "))
        result = json.loads(data)
        assert result["result"]["isError"] is True
        assert row_count(repository) == 0
