"""Actual SDK member attribution is retained; content and credentials are omitted."""

import json

import pytest

from loanreview.harness.trajectory import Trajectory


def test_sdk_source_member_and_secrets_are_filtered(tmp_path):
    from openjiuwen.agent_teams.schema.stream import TeamOutputSchema

    path = tmp_path / "trajectory.jsonl"
    writer = Trajectory(path, ["unique-private-bearer"])
    writer.chunk(
        TeamOutputSchema(
            type="custom",
            index=0,
            source_member="payment_reviewer",
            payload={
                "event_type": "tool_result",
                "tool_name": "mcp_lr_checks_run",
                "text": "secret original document",
                "status": "unique-private-bearer 00000000000",
                "arguments": {"account": "1234567890123"},
            },
        )
    )
    record = json.loads(path.read_text())
    assert record["data"]["member_name"] == "payment_reviewer"
    assert record["data"]["status"] == "[secret] [redacted]"
    assert "text" not in record["data"] and "arguments" not in record["data"]
    assert "unique-private-bearer" not in path.read_text()


@pytest.mark.parametrize(
    "body",
    [
        "synthetic_head.middle-section.final_tail",
        "a.b_c-d.synthetic_tail",
        "synthetic_head." + "invented_tail_" * 30,
    ],
)
def test_trajectory_removes_entire_dotted_token_from_scalar_and_list_fields(tmp_path, body):
    token = "sk-" + body
    path = tmp_path / "synthetic.jsonl"
    writer = Trajectory(path, [])
    writer.write("tool_result", {"status": f"rejected ({token}).", "field_keys": [token], "total_tokens": 12})

    record = json.loads(path.read_text())
    assert record["data"] == {
        "status": "rejected ([redacted]).",
        "field_keys": ["***"],
        "total_tokens": 12,
    }


def test_trajectory_event_kind_redacted_before_truncation(tmp_path):
    token = "sk-" + "synthetic_head." + "invented_tail_" * 30
    path = tmp_path / "synthetic-kind.jsonl"
    writer = Trajectory(path, ["invented-known-value"])
    writer.chunk({"type": f"event {token} invented-known-value", "payload": {"status": "done"}})

    record = json.loads(path.read_text())
    assert record["kind"] == "event *** ***"
    assert record["data"] == {"status": "done"}
