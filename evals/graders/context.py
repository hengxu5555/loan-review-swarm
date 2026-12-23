"""CTX-T4: trusted per-call usage and bounded document reading observations."""

import re
from collections import defaultdict
from typing import Any

from .common import Metric, metric, observations
from .trajectory import calls

LIMITS = {
    "doc_clerk": 60000,
    "condition_analyst": 30000,
    "chief_reviewer": 40000,
    "completeness_reviewer": 40000,
    "contract_reviewer": 40000,
    "payment_reviewer": 40000,
}


def parse_pages(value: Any) -> list[int]:
    if isinstance(value, list):
        return value if len(value) <= 200 and all(type(p) is int and 1 <= p <= 200 for p in value) else []
    if not isinstance(value, str):
        return []
    pages: list[int] = []
    for item in value.split(","):
        if not re.fullmatch(r"\s*\d+(?:-\d+)?\s*", item):
            return []
        bounds = [int(p) for p in item.strip().split("-")]
        low, high = bounds[0], bounds[-1]
        if not 1 <= low <= high <= 200:
            return []
        pages.extend(range(low, high + 1))
    return pages if len(pages) <= 200 else []


def grade(events: list[dict[str, Any]], document_count: int | None = None) -> dict[str, Metric]:
    usages: dict[str, list[int]] = defaultdict(list)
    output_calls: dict[str, int] = defaultdict(int)
    totals: dict[str, dict[str, int]] = defaultdict(lambda: {"input": 0, "output": 0})
    for event in observations(events, "model_call"):
        role, count, outgoing = event.get("member_name"), event.get("input_tokens"), event.get("output_tokens")
        if role in LIMITS and type(count) is int and count >= 0:
            usages[role].append(count)
            totals[role]["input"] += count
            if type(outgoing) is int and outgoing >= 0:
                totals[role]["output"] += outgoing
                output_calls[role] += 1
    result = {
        f"context_peak.{role}": metric(
            max(usages[role]) if usages[role] else None,
            reason="未采集该角色可信模型输入令牌",
            details={"limit": limit, "calls": len(usages[role])},
        )
        for role, limit in LIMITS.items()
    }
    result["context_budget_violations"] = metric(
        sum(count > LIMITS[role] for role in usages for count in usages[role]) if any(usages.values()) else None,
        reason="未采集逐次模型用量",
    )
    for role in LIMITS:
        result[f"tokens_in.{role}"] = metric(totals[role]["input"] if usages[role] else None, reason="无该角色可信用量")
        result[f"tokens_out.{role}"] = metric(
            totals[role]["output"] if usages[role] and output_calls[role] == len(usages[role]) else None,
            reason="无该角色可信用量",
        )
    tools = calls(events)
    sequences: dict[str, tuple[str, int, int]] = {}
    max_pages = 0
    observed_reads = False
    clerk_docs: set[str] = set()
    began_submission = False
    for call in tools:
        role = call.get("member_name")
        name = call.get("tool_name", "").removeprefix("mcp_lr_")
        if role == "doc_clerk" and name == "fields_submit":
            began_submission = True
        if name != "doc_read":
            if role:
                sequences.pop(role, None)
            continue
        pages = parse_pages(call.get("pages", [call["page"]] if "page" in call else []))
        if not pages or "doc_id" not in call:
            continue
        if role == "doc_clerk" and not began_submission:
            clerk_docs.add(call["doc_id"])
        if role not in {"completeness_reviewer", "contract_reviewer", "payment_reviewer"}:
            continue
        observed_reads = True
        for page in pages:
            previous = sequences.get(role)
            length = previous[2] + 1 if previous and previous[0] == call["doc_id"] and page == previous[1] + 1 else 1
            sequences[role] = (call["doc_id"], page, length)
            max_pages = max(max_pages, length)
    result["reviewer_max_contiguous_pages"] = metric(
        max_pages if observed_reads else None, reason="未采集审查员读页参数"
    )
    result["clerk_read_all_before_submit"] = metric(
        len(clerk_docs) >= document_count
        if document_count and (began_submission or len(clerk_docs) >= document_count)
        else None,
        reason="缺少完整单据数或录入前读页观测",
    )
    return result
