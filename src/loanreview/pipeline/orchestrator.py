"""Run the baseline against a frozen input and policy snapshot."""

import json

from loguru import logger

from loanreview.llm.structured import StructuredClient, configured
from loanreview.review.engine import evaluate_facts
from loanreview.schemas import Policy
from loanreview.store.models import RunRow
from loanreview.store.repository import Repository


def execute_run(repo: Repository, run: RunRow) -> None:
    try:
        facts = repo.facts(run.case_id)
        policies = [Policy.model_validate(p) for p in json.loads(run.policy_snapshot)]
        repo.publish(
            run.case_id,
            "核验材料、合同、支付与日期",
            run_id=run.run_id,
            kind="task",
            detail={"task_id": "baseline", "status": "running"},
        )
        client = (
            StructuredClient(
                repo.settings,
                usage_sink=lambda usage: repo.record_swarm_usage(run.run_id, usage.input_tokens, usage.output_tokens),
            )
            if configured(repo.settings) and run.requested_mode != "swarm"
            else None
        )
        findings = evaluate_facts(
            facts, policies, include_history=True, client=client, threshold=repo.settings.semantic_pass_threshold
        )
        repo.finish_run(run.run_id, findings)
        repo.publish(
            run.case_id,
            "确定性核验完成",
            run_id=run.run_id,
            kind="task",
            detail={"task_id": "baseline", "status": "completed"},
        )
    except Exception:
        logger.exception("Local review failed for case {}", run.case_id)
        repo.fail_run(run.run_id, "审核未完成，详见本地服务日志；可修复后重新启动")


def run_case(repo: Repository, case_id: str, mode: str = "pipeline") -> RunRow:
    run = repo.begin_run(case_id, mode)
    if run.mode == "swarm":
        import asyncio

        from loanreview.swarm.runner import close_case, execute_swarm

        async def run_team() -> None:
            await execute_swarm(repo, run)
            await close_case(case_id)

        asyncio.run(run_team())
    else:
        execute_run(repo, run)
    return run
