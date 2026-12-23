"""Next-call budget checks use synthetic usage and a temporary durable ledger, never a model."""

from functools import partial
from types import SimpleNamespace

import pytest
from openjiuwen.core.single_agent.rail.base import ModelCallInputs

from loanreview.config import Settings
from loanreview.harness.budget import BudgetCheckpoint
from loanreview.harness.guard import RoleGuard
from loanreview.store.db import transaction
from loanreview.store.models import RunRow
from loanreview.store.repository import Repository
from loanreview.swarm.control import RunControl


@pytest.fixture
def ledger(tmp_path):
    repo = Repository(Settings(_env_file=None, var_dir=tmp_path / "state",
        db_url=f"sqlite:///{tmp_path}/synthetic.db", swarm_token_budget=100))
    with transaction(repo.engine) as session:
        session.add(RunRow(run_id="synthetic", case_id="synthetic-case", requested_mode="agents", mode="agents",
            status="running", started_at="synthetic", facts_hash="", policy_snapshot="[]"))
    try:
        yield repo
    finally:
        repo.engine.dispose()


def usage(incoming, outgoing, total=None):
    return SimpleNamespace(input_tokens=incoming, output_tokens=outgoing,
        total_tokens=incoming + outgoing if total is None else total)


def guard_for(control, member="doc_clerk", *, single=False):
    return RoleGuard(member, {}, control, [], single_mode=single)


async def observed(guard, value):
    await guard.after_model_call(SimpleNamespace(
        inputs=ModelCallInputs(response=SimpleNamespace(usage_metadata=value, content=""))))


async def before(guard):
    stopped = []
    await guard.before_model_call(SimpleNamespace(inputs=ModelCallInputs(), request_force_finish=stopped.append))
    return stopped


@pytest.mark.parametrize("mode", ["team", "flow", "single"])
async def test_next_call_uses_shared_tool_usage_without_charging_forecast(ledger, mode):
    if mode == "flow":
        from openjiuwen.agent_teams.workflow.engine.budget import BudgetLedger

        from loanreview.harness.flow_runner import FlowBackend, FlowControl

        control = FlowControl(100)
        checkpoint = BudgetCheckpoint(ledger, "synthetic", control)
        backend = SimpleNamespace(checkpoint=checkpoint, control=control, budget=BudgetLedger(total=100),
            workflow_budget=None, _charged=0, _closed=False)
        control.usage_checkpoint = partial(FlowBackend.checkpoint_usage, backend)
    else:
        control = RunControl(100)
        checkpoint = BudgetCheckpoint(ledger, "synthetic", control)
        control.usage_checkpoint = checkpoint
    guard = guard_for(control, single=mode != "team")
    assert not await before(guard)
    await observed(guard, usage(30, 2))
    ledger.record_swarm_usage("synthetic", 50, 0)  # An independently accounted judge/VLM request.

    stopped = await before(guard)

    assert stopped and control.failed.is_set()
    assert "上次输入" in control.reason and "18" in control.reason
    assert stopped[0]["reason"] == control.reason
    assert control.remaining_tokens == 18
    assert (control.tokens_in, control.tokens_out, control.reported_in, control.reported_out) == (30, 2, 30, 2)
    checkpoint()
    checkpoint()
    assert checkpoint.totals() == (80, 2)  # No estimated request was added to either ledger.


async def test_recent_input_is_role_specific_and_survives_guard_recreation(ledger):
    control = RunControl(100)
    control.usage_checkpoint = BudgetCheckpoint(ledger, "synthetic", control)
    await observed(guard_for(control), usage(30, 1))
    other = guard_for(control, "payment_reviewer")
    await observed(other, usage(5, 1))
    ledger.record_swarm_usage("synthetic", 40, 0)

    assert not await before(other)  # The other role's 30-token input cannot stop this role.
    assert await before(guard_for(control))  # New Rail instance retains this role's observation.
    assert control.last_input_tokens == {"doc_clerk": 30, "payment_reviewer": 5}


async def test_precheck_uses_latest_input_instead_of_lifetime_maximum(ledger):
    control = RunControl(100)
    control.usage_checkpoint = BudgetCheckpoint(ledger, "synthetic", control)
    guard = guard_for(control)
    await observed(guard, usage(30, 1))
    await observed(guard, usage(5, 1))
    ledger.record_swarm_usage("synthetic", 40, 0)
    assert not await before(guard)
    assert control.remaining_tokens == 23 and control.last_input_tokens["doc_clerk"] == 5


@pytest.mark.parametrize("remaining,blocked", [(29, True), (30, False), (31, False), (0, True)])
async def test_strict_forecast_comparison_preserves_exact_budget_stop(ledger, remaining, blocked):
    control = RunControl(100)
    checkpoint = BudgetCheckpoint(ledger, "synthetic", control)
    control.usage_checkpoint = checkpoint
    guard = guard_for(control)
    await observed(guard, usage(30, 1))
    ledger.record_swarm_usage("synthetic", 69 - remaining, 0)
    assert bool(await before(guard)) is blocked
    assert control.remaining_tokens == remaining
    assert sum(checkpoint.totals()) == 100 - remaining


async def test_scripted_usage_without_role_observation_does_not_invent_forecast(ledger):
    control = RunControl(100)
    control.usage_checkpoint = BudgetCheckpoint(ledger, "synthetic", control)
    control.add_usage(usage(4, 1))  # Existing scripts can account usage directly, without a model callback.
    ledger.record_swarm_usage("synthetic", 94, 0)
    assert not await before(guard_for(control))
    assert control.remaining_tokens == 1 and control.last_input_tokens == {}


@pytest.mark.parametrize("value", [None, usage(-1, 2), usage(True, 1), usage(5, 1, total=9)])
async def test_unknown_or_invalid_usage_still_fails_without_forecast_or_charge(ledger, value):
    control = RunControl(100)
    checkpoint = BudgetCheckpoint(ledger, "synthetic", control)
    control.usage_checkpoint = checkpoint
    guard = guard_for(control)
    await observed(guard, value)
    assert control.failed.is_set() and "可核实" in control.reason
    assert control.last_input_tokens == {}
    assert checkpoint.totals() == (0, 0)
    assert await before(guard)


def test_remaining_tokens_include_pending_sdk_delta_once(ledger):
    control = RunControl(100)
    checkpoint = BudgetCheckpoint(ledger, "synthetic", control)
    control.add_usage(usage(10, 2))
    assert control.remaining_tokens == 88  # Compatibility without an attached durable checkpoint.
    checkpoint()
    control.add_usage(usage(4, 1))
    assert control.remaining_tokens == 83
    checkpoint()
    checkpoint()
    assert checkpoint.totals() == (14, 3) and control.remaining_tokens == 83
    ledger.record_swarm_usage("synthetic", 20, 0)
    checkpoint()
    assert control.remaining_tokens == 63 and checkpoint.totals() == (34, 3)


async def test_precheck_does_not_replace_server_stop_reason(ledger):
    control = RunControl(100)
    control.usage_checkpoint = BudgetCheckpoint(ledger, "synthetic", control)
    with transaction(ledger.engine) as session:
        row = session.get(RunRow, "synthetic")
        row.status = "failed"
        session.add(row)
    assert await before(guard_for(control))
    assert "服务端已停止" in control.reason
