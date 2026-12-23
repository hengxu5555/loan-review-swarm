"""SDK loader and control branches only; real service validation is a separate profile."""

import pytest
from openjiuwen.agent_teams.workflow.engine import MockBackend, run_workflow
from openjiuwen.agent_teams.workflow.engine.backends.mock import SKIP

from scripts.flow_smoke import FLOW, fixtures, smoke, workflow_args


@pytest.mark.parametrize("with_human", [False, True])
async def test_real_sdk_loader_completes_mock_phases(with_human: bool) -> None:
    """ORC-R6.1: real loader and MockBackend exercise all six phases, no real model claims."""
    output = await smoke(with_human=with_human)
    assert output["model_calls"] == output["business_tool_calls"] == 0
    assert [item["task_id"] for item in output["result"]["steps"]] == [
        "docs",
        "cond",
        "completeness",
        "contract",
        "payment",
        "cond_close",
    ]
    assert len(output["result"]["decisions"]["decisions"]) == int(with_human)


async def test_flow_does_not_proceed_without_human_response() -> None:
    """ORC-R3.3: skipped human answer cannot advance the draft/report phase."""
    data = fixtures(with_human=True)
    data["放款审核员"] = SKIP
    result = await run_workflow(
        str(FLOW), args=workflow_args("C-SYNTHETIC"), backend=MockBackend(fixtures=data), strict=True
    )
    assert result["status"] == "awaiting_human"
    assert result["report"] is None


async def test_flow_blocks_missing_member_result() -> None:
    """ORC-R6.1: blocked upstream task cannot be presented as a successful report."""
    data = fixtures()
    data["docs"]["status"] = "blocked"
    with pytest.raises(Exception, match="尚未完成"):
        await run_workflow(
            str(FLOW), args=workflow_args("C-SYNTHETIC"), backend=MockBackend(fixtures=data), strict=True
        )


async def test_flow_drafts_before_human_and_refreshes_owned_stale_checks() -> None:
    """ORC-R3.3 ORC-R6.1: draft precedes human review; stale checks return to their owning task."""
    data = fixtures(with_human=True)
    data["record_decisions"]["stale_checks"] = ["C-APR-002"]
    data["refresh_cond_close"] = data["cond_close"]
    calls = []

    def respond(prompt, opts, schema, rng):
        calls.append((opts["label"], prompt))
        return data[opts["label"]]

    result = await run_workflow(
        str(FLOW), args=workflow_args("C-SYNTHETIC"), backend=MockBackend(responder=respond), strict=True
    )
    prompts = dict(calls)
    labels = [label for label, _ in calls]
    assert "先调用 report_draft" in prompts["pending"]
    assert labels.index("record_decisions") < labels.index("refresh_cond_close") < labels.index("report")
    assert "本次只刷新这些stale_checks" in prompts["refresh_cond_close"]
    assert "先report_draft再report_render" in prompts["report"]
    assert result["refreshes"][0]["task_id"] == "cond_close"
