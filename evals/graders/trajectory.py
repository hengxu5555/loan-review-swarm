from collections import Counter
from typing import Any

from loanreview.harness.roles import load_task_graph

from .common import Metric, metric, observations, ratio, unobserved


def check_task_graph(tasks: list[dict[str, Any]], expected: list[dict[str, Any]] | None = None) -> bool:
    expected = load_task_graph() if expected is None else expected
    if len(tasks) != len(expected) or len({task.get("task_id") for task in tasks}) != len(tasks):
        return False
    wanted = {item["task_id"]: item for item in expected}
    for task in tasks:
        reference = wanted.get(task.get("task_id"))
        if reference is None or task.get("assignee") != reference["assignee"]:
            return False
        reviewers = task.get("reviewer_types", [reviewer["type"] for reviewer in task.get("reviewer", [])])
        expected_reviewers = [reviewer["type"] for reviewer in reference.get("reviewer", [])]
        if (
            sorted(task.get("depends_on", [])) != sorted(reference.get("depends_on", []))
            or sorted(reviewers) != sorted(expected_reviewers)
            or task.get("max_review_rounds", 2) != 2
        ):
            return False
    return True


def calls(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    values = [dict(event.get("data", event)) for event in events if event.get("kind") in {"tool_call", "tool_result"}]
    merged: dict[str, dict[str, Any]] = {}
    for index, value in enumerate(values):
        key = str(value.get("call_id") or f"unpaired-{index}")
        merged[key] = {**merged.get(key, {}), **value}
    return list(merged.values())


def repeated_work(events: list[dict[str, Any]]) -> Metric:
    stream = calls(events)
    if not stream:
        return metric(None, reason="没有结构化工具轨迹")
    fields: set[tuple[str, str, str]] = set()
    checks: set[tuple[str, str]] = set()
    repeated = 0
    for item in stream:
        name = item.get("tool_name", "").removeprefix("mcp_lr_")
        if name not in {"fields_submit", "checks_run", "semantic_judge"}:
            continue
        if type(item.get("ok")) is not bool:
            return metric(None, reason="缺少工具完成结果，不能把发起调用视为成功重复")
        if not item["ok"]:
            continue
        if name == "fields_submit":
            if not {"field_keys", "doc_id", "submission_outcomes", "args_sha"} <= set(item):
                return metric(None, reason="字段轨迹缺少参数指纹或拒收结果，不能推断重复工作")
            outcomes = {value["key"]: value["accepted"] for value in item["submission_outcomes"]}
            for key in item["field_keys"]:
                if key not in outcomes:
                    return metric(None, reason="字段没有对应的接收结果")
                if outcomes[key]:
                    pair = (item["doc_id"], key, item["args_sha"])
                    repeated += pair in fields
                    fields.add(pair)
                else:
                    fields = {value for value in fields if value[:2] != (item["doc_id"], key)}
        else:
            if not {"check_stamps", "check_ids"} <= set(item):
                return metric(None, reason="检查轨迹缺少逐项依赖事实指纹，不能用批次指纹推断重复运行")
            for check in item["check_ids"]:
                stamp = item["check_stamps"].get(check)
                if not stamp:
                    return metric(None, reason="检查缺少对应的依赖事实指纹")
                check_pair = (check, stamp)
                repeated += check_pair in checks
                checks.add(check_pair)
    return metric(repeated)


def grade(
    state: dict[str, Any] | None, events: list[dict[str, Any]], run: dict[str, Any] | None = None
) -> dict[str, Metric]:
    requested = {task["task_id"]: task for task in observations(events, "task_graph_requested") if "task_id" in task}
    tasks = [{**requested.get(task.get("task_id"), {}), **task} for task in observations(events, "task_created")]
    audits = state.get("audits") if state is not None else None
    result = {
        "task_graph_accuracy": metric(check_task_graph(tasks))
        if tasks and all({"task_id", "assignee", "depends_on", "reviewer_types"} <= set(task) for task in tasks)
        else metric(None, reason="未采集完整任务创建参数"),
        "repeated_work": repeated_work(events),
    }
    if audits is None:
        result.update(unobserved(["unauthorized_calls", "tool_error_rate"], "缺少服务端调用审计"))
    else:
        codes = Counter(item.get("code") or "UNKNOWN" for item in audits if not item.get("ok"))
        result["unauthorized_calls"] = metric(codes.get("E_ACTOR", 0))
        result["tool_error_rate"] = ratio(sum(codes.values()), len(audits))
        result["tool_error_rate"]["details"] = dict(codes)
    for name, source in (("tokens_in", "tokens_in"), ("tokens_out", "tokens_out"), ("latency_s", "latency_s")):
        result[name] = metric(
            run.get(source) if run and run.get("model_executed") else None, reason="未观测到真实模型运行用量/耗时"
        )
    return result
