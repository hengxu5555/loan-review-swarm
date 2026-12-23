"""FIN-T13: native outer-loop limits must share, not reset, durable usage."""

from types import SimpleNamespace

import pytest


def test_native_completion_is_mounted_for_all_team_agents(tmp_path):
    from loanreview.harness.settings import ModelAlias, Settings
    from loanreview.harness.team_spec import build_team_spec

    model = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="offline-fixture", model="offline")
    settings = Settings(_env_file=None, LR_MODEL_MAIN=model, LR_MODEL_READER=model)
    spec = build_team_spec("fixture", settings, var_dir=tmp_path)
    for agent in spec.agents.values():
        rail = next(rail for rail in agent.rails if rail.type == "loanreview.task_completion")
        assert rail.params["max_rounds"] == agent.max_iterations
        assert rail.params["timeout_seconds"] == settings.case_timeout_s


@pytest.mark.parametrize("reason", ["rounds", "timeout", "budget", "missing_usage", "server_failed"])
def test_native_limits_stop_without_model_or_new_ledger(reason):
    from openjiuwen.harness.rails.task_completion_rail import TaskCompletionRail
    from openjiuwen.harness.schema.stop_condition import StopEvaluationContext

    from loanreview.harness.completion import completion_rail
    from loanreview.swarm.control import RunControl

    control = RunControl(30)
    checkpoints = []

    def checkpoint():
        checkpoints.append(True)
        if reason == "server_failed":
            control.fail("服务端判定用量不可信")

    control.usage_checkpoint = checkpoint
    rail = completion_rail(control, max_rounds=3, timeout_seconds=10)
    assert isinstance(rail, TaskCompletionRail)
    assert rail.completion_promise is None and rail._goal_manager is None
    context = StopEvaluationContext(iteration=0, elapsed_seconds=0)
    if reason == "rounds":
        context.iteration = 3
    elif reason == "timeout":
        context.elapsed_seconds = 10
    elif reason == "budget":
        control.add_usage(SimpleNamespace(input_tokens=20, output_tokens=10, total_tokens=30))
    elif reason == "missing_usage":
        control.add_usage(None)
    assert any(evaluator.should_stop(context) for evaluator in rail.build_evaluators())
    assert checkpoints and control.failed.is_set()
    for evaluator in rail.build_evaluators():
        evaluator.reset()
    assert control.failed.is_set()  # A resume/retry cannot mint a fresh run budget.


def test_context_local_token_counter_never_replaces_shared_ledger():
    from openjiuwen.harness.schema.stop_condition import StopEvaluationContext

    from loanreview.harness.completion import completion_rail
    from loanreview.swarm.control import RunControl

    control = RunControl(100)
    evaluators = completion_rail(control, max_rounds=3, timeout_seconds=10).build_evaluators()
    assert not any(item.should_stop(StopEvaluationContext(token_usage=10000)) for item in evaluators)
    control.closed = True
    assert any(item.should_stop(StopEvaluationContext()) for item in evaluators)


def test_shared_ledger_includes_tool_judge_and_other_member(tmp_path):
    from openjiuwen.harness.schema.stop_condition import StopEvaluationContext

    from loanreview.config import Settings
    from loanreview.harness.budget import BudgetCheckpoint
    from loanreview.harness.completion import completion_rail
    from loanreview.store.agent_store import begin_agent_run, open_agent_case
    from loanreview.store.repository import Repository
    from loanreview.swarm.control import RunControl

    repo = Repository(
        Settings(_env_file=None, db_url=f"sqlite:///{tmp_path}/ledger.db", var_dir=tmp_path, lr_allowed_roots="data/v2")
    )
    try:
        run = begin_agent_run(repo, open_agent_case(repo, "data/v2/dev/dev-003"))
        repo.record_swarm_usage(run.run_id, 20, 0)  # Earlier real service-ledger charge.
        control = RunControl(30)
        checkpoint = BudgetCheckpoint(repo, run.run_id, control)
        control.usage_checkpoint = checkpoint
        control.add_usage(SimpleNamespace(input_tokens=5, output_tokens=5, total_tokens=10))
        rail = completion_rail(control, max_rounds=30, timeout_seconds=900)
        assert any(item.should_stop(StopEvaluationContext(token_usage=0)) for item in rail.build_evaluators())
        assert checkpoint.totals() == (25, 5)
        for item in rail.build_evaluators():
            item.reset()
        assert checkpoint.totals() == (25, 5) and control.failed.is_set()
    finally:
        repo.engine.dispose()
