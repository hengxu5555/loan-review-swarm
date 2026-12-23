from types import SimpleNamespace

import pytest

from loanreview.harness.flow_runner import workflow_args
from loanreview.harness.segmented import doc_prompt, document_gaps, run_documents, task_hint


def test_reuse_only_complete_current_business_receipts():
    from loanreview.harness.segmented import reusable_checks

    owners = workflow_args("A-synthetic")["check_tasks"]
    assert set(reusable_checks("cond", owners, ["C-APR-002"])) == {"C-APR-001", "C-APR-003"}
    assert not reusable_checks("cond", owners, ["C-APR-003"])
    assert not reusable_checks("pending", owners, [])
    assert not reusable_checks("cond_close", owners, ["C-APR-002"])
    assert not reusable_checks("refresh_contract", owners, [])
    assert "task_id" in task_hint("cond_close", owners)


def test_segmented_role_checks_match_the_registered_owners():
    graph = workflow_args("A-synthetic")
    for check_id, task in graph["check_tasks"].items():
        assert check_id in task_hint(task, graph["check_tasks"])
    assert "semantic_judge" in task_hint("contract", graph["check_tasks"])
    assert "C-APR-002" not in task_hint("cond", graph["check_tasks"])
    assert "report_draft" in task_hint("pending", graph["check_tasks"])


def test_child_document_gaps_and_seal_checks_are_scoped():
    docs = {"D01": SimpleNamespace(doc_id="a", source_doc_id=None, doc_type="loan_contract"),
            "D02": SimpleNamespace(doc_id="b", source_doc_id=None, doc_type="invoice"),
            "D03": SimpleNamespace(doc_id="c", source_doc_id="a", doc_type="board_resolution")}
    missing = {"D02": ["amount"], "D03": ["matters"]}
    assert document_gaps("D01", docs, missing, set()) == {"D01": ["seal_inspect"], "D03": ["matters"]}
    assert not document_gaps("D01", docs, {}, {"a"})
    prompt = doc_prompt("case", "D01", 3, {"D03": ["matters"]})
    assert "D03" in prompt and "matters" in prompt and "逐页" in prompt
    assert "不得" in prompt and "doc_classify" in prompt and "重复" in prompt


async def test_segmented_worker_cannot_claim_success_over_missing_receipts():
    calls = []

    async def fake(short, prompt, attempt):
        calls.append((short, attempt))
        return {"status": "completed", "summary": "claimed", "task_id": "docs"}

    with pytest.raises(ValueError, match="D01"):
        await run_documents("case", {"D01": 2, "D02": 1}, lambda key: {key: ["missing"]}, fake)
    assert calls == [("D01", 1), ("D01", 2)]


async def test_segmented_worker_retries_only_the_incomplete_document():
    calls = []
    pending = {"D01": ["title"], "D02": ["amount"]}

    async def fake(short, prompt, attempt):
        calls.append((short, attempt))
        if short == "D02" or attempt == 2:
            pending.pop(short)
        return {"task_id": "docs", "status": "completed", "summary": short}

    result = await run_documents("case", {"D01": 2, "D02": 1}, lambda k: {k: pending[k]} if k in pending else {}, fake)
    assert calls == [("D01", 1), ("D01", 2), ("D02", 1)]
    assert result["task_id"] == "docs" and result["status"] == "completed"
