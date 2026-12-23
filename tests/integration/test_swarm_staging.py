import hashlib

import pytest
from sqlmodel import Session, select

from loanreview.mcp_server.guards import MEMBERS
from loanreview.mcp_server.service import ReviewTools
from loanreview.rules import registry
from loanreview.schemas import CheckKind
from loanreview.store.models import RunRow, SwarmGrantRow
from loanreview.store.swarm_store import resolve, routed, stage_repository


def prepare(repository, monkeypatch):
    monkeypatch.setattr("loanreview.swarm.runner.is_available", lambda settings: True)
    run = repository.begin_run("dev-001", "swarm")
    tokens = repository.issue_swarm_tokens(run.run_id, sorted(MEMBERS))
    return run, tokens


def test_grants_are_hashed_revocable_and_case_bound(repository, monkeypatch):
    run, tokens = prepare(repository, monkeypatch)
    assert len(set(tokens.values())) == 5
    with Session(repository.engine) as session:
        grants = session.exec(select(SwarmGrantRow)).all()
        assert {g.token_hash for g in grants} == {hashlib.sha256(t.encode()).hexdigest() for t in tokens.values()}
    principal = resolve(repository, tokens["payment_reviewer"])
    assert principal.run_id == run.run_id
    service = ReviewTools(routed(repository, principal), principal)
    with pytest.raises(PermissionError):
        service.rules_run("dev-001", "contract_reviewer", ["C-CON-001"])
    with pytest.raises(PermissionError):
        service.rules_run("foreign", "payment_reviewer", ["C-USE-004"])
    repository.revoke_swarm_tokens(run.run_id)
    assert resolve(repository, tokens["payment_reviewer"]) is None


def test_partial_swarm_is_isolated_and_fallback_clean(repository, monkeypatch):
    run, tokens = prepare(repository, monkeypatch)
    principal = resolve(repository, tokens["payment_reviewer"])
    ReviewTools(routed(repository, principal), principal).rules_run("dev-001", "payment_reviewer", ["C-USE-004"])
    assert repository.findings("dev-001") == []
    assert stage_repository(repository, run.run_id).findings("dev-001")
    with pytest.raises(ValueError, match="覆盖不完整"):
        repository.complete_swarm_run(run.run_id)
    fallback = repository.fallback_swarm_run(run.run_id, "local test failure")
    assert fallback.mode == "pipeline" and repository.findings("dev-001") == []
    assert resolve(repository, tokens["payment_reviewer"]) is None


def test_full_swarm_commits_once_then_rejects_tool_recheck(repository, monkeypatch):
    run, tokens = prepare(repository, monkeypatch)
    for check_id, spec in registry.all_specs().items():
        principal = resolve(repository, tokens[spec.owner_role])
        ReviewTools(routed(repository, principal), principal).rules_run(
            "dev-001", spec.owner_role, [check_id], semantic=spec.kind != CheckKind.DETERMINISTIC
        )
    assert repository.findings("dev-001") == []
    repository.complete_swarm_run(run.run_id)
    findings = repository.findings("dev-001")
    assert {f.check_id for f in findings} == set(registry.all_specs())
    assert repository.detail("dev-001").case.status == "awaiting_human"
    with pytest.raises(ValueError):
        repository.complete_swarm_run(run.run_id)
    principal = resolve(repository, tokens["payment_reviewer"])
    with pytest.raises(ValueError):
        ReviewTools(routed(repository, principal), principal).rules_run("dev-001", "payment_reviewer", ["C-USE-004"])
    assert repository.findings("dev-001") == findings


def test_budget_and_restart_revoke_grants(repository, monkeypatch):
    run, tokens = prepare(repository, monkeypatch)
    repository.settings.swarm_token_budget = 10
    with pytest.raises(ValueError, match="预算"):
        repository.record_swarm_usage(run.run_id, 8, 3)
    with Session(repository.engine) as session:
        record = session.get(RunRow, run.run_id)
        assert record.tokens_in == 8 and record.tokens_out == 3
    repository.recover_interrupted_runs()
    assert all(resolve(repository, token) is None for token in tokens.values())


def test_dynamic_http_tokens_route_to_staging_and_revoke_mid_session(repository, monkeypatch):
    from fastapi.testclient import TestClient

    from loanreview.mcp_server.server import create_server

    run, tokens = prepare(repository, monkeypatch)
    app = create_server(repository, dynamic=True).http_app(path="/mcp")
    headers = {
        "accept": "application/json, text/event-stream",
        "content-type": "application/json",
        "authorization": "Bearer " + tokens["payment_reviewer"],
    }
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "staging-test", "version": "1"},
        },
    }
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "rules_run",
            "arguments": {"case_id": "dev-001", "actor": "payment_reviewer", "check_ids": ["C-USE-004"]},
        },
    }
    with TestClient(app) as client:
        response = client.post("/mcp", headers=headers, json=initialize)
        assert response.status_code == 200
        headers["mcp-session-id"] = response.headers["mcp-session-id"]
        client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        response = client.post("/mcp", headers=headers, json=call)
        assert response.status_code == 200
        assert repository.findings("dev-001") == []
        assert stage_repository(repository, run.run_id).findings("dev-001")
        repository.revoke_swarm_tokens(run.run_id)
        assert client.post("/mcp", headers=headers, json=call).status_code == 401
