"""ORC-R5.1/S6: SDK idle is nonterminal; completed emits a sentinel and finalizes."""


async def test_real_sdk_stream_lifetime_with_explicit_coordination_stub():
    from spikes.sdk_stream_probe import probe

    result = await probe()
    assert result["idle_stays_open"] and result["completion_closes_stream"] and result["finally_ran"]
    assert [item["payload"]["event_type"] for item in result["events"]] == ["team.idle", "team.completed"]
    assert all(item["source_member"] == "chief_reviewer" for item in result["events"])
