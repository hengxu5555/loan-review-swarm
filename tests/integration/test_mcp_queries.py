import pytest

from loanreview.mcp_server.guards import Principal
from loanreview.mcp_server.service import ReviewTools
from loanreview.schemas import ApprovalCondition


def service(repository, actor="payment_reviewer"):
    return ReviewTools(repository, Principal(actor, "dev-001"))


def test_document_queries_are_scoped_paginated_and_bounded(repository):
    tools = service(repository)
    doc = repository.facts("dev-001").documents[0]
    result = tools.doc_get_fields(doc.doc_id, 0, 2)
    assert len(result["items"]) == 2 and result["next_offset"] == 2
    text = tools.doc_get_text(doc.doc_id, 1, 0, 50)
    assert len(text["text"]) <= 8000 and text["items"]
    assert all(item["doc_id"] == doc.doc_id for item in text["items"])
    with pytest.raises(KeyError):
        tools.doc_get_fields("foreign:document", 0, 50)
    with pytest.raises(ValueError):
        tools.doc_get_text(doc.doc_id, 2, 0, 50)
    with pytest.raises(ValueError):
        tools.doc_get_fields(doc.doc_id, 0, 1000)


def test_evidence_reads_original_context_and_current_annotation_cache(repository):
    tools = service(repository)
    result = tools.rules_run("dev-001", "payment_reviewer", ["C-USE-004"])
    finding = result["findings"][0]
    evidence = tools.evidence_get(finding["finding_id"])
    assert evidence["contexts"]
    assert all(context["evidence"]["text"] in context["context"] for context in evidence["contexts"])
    annotated = tools.annotate(finding["finding_id"], "payment_reviewer", "从原文核对")
    cached = tools.rules_run("dev-001", "payment_reviewer", ["C-USE-004"])
    assert cached["findings"][0]["finding_id"] == annotated.finding_id


def test_condition_candidates_role_and_binding_are_enforced(repository):
    with pytest.raises(PermissionError):
        service(repository).conditions_get("dev-001")
    tools = service(repository, "condition_analyst")
    candidates = tools.conditions_get("dev-001")
    assert candidates["candidates"]
    candidate = candidates["candidates"][0]
    forged = ApprovalCondition(
        cond_id="dev-001:cond:1",
        text=candidate["value"],
        category="pre_disbursement",
        bound_check_id="C-USE-004",
        evidence=candidate["evidence"],
        parse_confidence=1,
    )
    with pytest.raises(ValueError):
        tools.conditions_save("dev-001", "condition_analyst", [forged])
    with pytest.raises(ValueError):
        tools.conditions_save("dev-001", "condition_analyst", [])


def test_completed_decision_cannot_be_accessed_across_cases(repository):
    with pytest.raises(PermissionError):
        service(repository).decisions_list("foreign", 0, 50)
    assert service(repository).decisions_list("dev-001", 0, 50)["count"] == 0
    with pytest.raises(ValueError):
        service(repository).policy_search("made-up-check", 0, 50)
