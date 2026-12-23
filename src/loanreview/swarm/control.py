"""Run-local limits and fixed workflow validation, independent of the SDK."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

LEADER = "chief_reviewer"
HUMAN = "loan_officer"
TASKS: dict[str, tuple[str, list[str]]] = {
    "cond": ("condition_analyst", []),
    "docs": ("completeness_reviewer", ["cond"]),
    "contract": ("contract_reviewer", []),
    "payment": ("payment_reviewer", []),
}
MEMBERS = [LEADER, *(value[0] for value in TASKS.values())]


@dataclass
class RunControl:
    budget: int
    failed: asyncio.Event = field(default_factory=asyncio.Event)
    reason: str = ""
    closed: bool = False
    committed: bool = False
    created: bool = False
    task_records: dict[str, dict[str, Any]] = field(default_factory=dict)
    completed: set[str] = field(default_factory=set)
    verified: set[str] = field(default_factory=set)
    conditions_ready: asyncio.Event = field(default_factory=asyncio.Event)
    tokens_in: int = 0
    tokens_out: int = 0
    reported_in: int = 0
    reported_out: int = 0
    review_packets: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    skill_snapshot: dict[str, Any] = field(default_factory=dict)
    experience_sink: Callable[[str, str, dict[str, str], float | None], None] | None = None
    experience_drafts: list[tuple[str, str, dict[str, str], float | None]] = field(default_factory=list)
    usage_checkpoint: Callable[[], None] | None = None
    shared_tokens_used: int | None = None
    last_input_tokens: dict[str, int] = field(default_factory=dict)

    @property
    def remaining_tokens(self) -> int:
        """Durable SDK/tool usage plus only the SDK increment not yet reported."""
        used = self.tokens_in + self.tokens_out
        if self.shared_tokens_used is not None:
            used = self.shared_tokens_used + used - self.reported_in - self.reported_out
        return max(0, self.budget - used)

    def fail(self, reason: str) -> None:
        if not self.failed.is_set():
            self.reason = reason
            self.failed.set()
            self.conditions_ready.set()

    def add_usage(self, usage: Any) -> None:
        incoming = getattr(usage, "input_tokens", None)
        outgoing = getattr(usage, "output_tokens", None)
        total = getattr(usage, "total_tokens", None)
        if (type(incoming) is not int or type(outgoing) is not int or incoming < 0 or outgoing < 0
                or incoming + outgoing <= 0 or (total is not None and total != incoming + outgoing)):
            self.fail("模型未返回可核实的令牌用量")
            return
        self.tokens_in += incoming
        self.tokens_out += outgoing
        if self.tokens_in + self.tokens_out >= self.budget:
            self.fail("蜂群达到令牌预算")

    @property
    def complete(self) -> bool:
        return self.created and set(TASKS) <= self.completed and set(TASKS) <= self.verified

    def observe(self, event_type: str, payload: dict[str, Any]) -> None:
        task_id = payload.get("task_id")
        if event_type.startswith("task_") and task_id is not None:
            if task_id not in TASKS:
                self.fail("蜂群创建了任务图以外的任务")
            elif event_type == "task_completed":
                self.completed.add(task_id)
            elif event_type == "task_verified":
                self.verified.add(task_id)
                # SDK sends TASK_VERIFIED instead of TASK_COMPLETED for reviewed
                # tasks; this is the trusted IN_REVIEW -> COMPLETED transition.
                self.completed.add(task_id)
            elif event_type in {"task_revision_requested", "task_started"}:
                self.completed.discard(task_id)
                self.verified.discard(task_id)
        if "cond" in self.completed and "cond" in self.verified:
            self.conditions_ready.set()

    def allow_tool(self, member: str, name: str, args: dict[str, Any]) -> bool:
        if self.closed or self.failed.is_set():
            return False
        if name == "create_task":
            return self._create_tasks(member, args)
        if name == "update_task":
            return (not self.committed and member == LEADER and args.get("task_id") in TASKS
                    and set(args) <= {"task_id", "title", "content"})
        if name == "member_complete_task":
            task = TASKS.get(args.get("task_id", ""))
            return not self.committed and task is not None and task[0] == member
        if name == "verify_task":
            task_id = args.get("task_id")
            if self.committed or member not in {"verifier_1", "challenger_1"} or task_id not in TASKS:
                return False
            if member == "challenger_1" and task_id != "payment":
                return False
            if args.get("decision") == "fail":
                return True
            return args.get("decision") == "pass" and self.has_review_findings(TASKS[task_id][0])
        if name == "view_task":
            return True
        if name == "send_message":
            return member in MEMBERS
        prefix = "mcp_loan-review_"
        if not name.startswith(prefix) or member not in MEMBERS:
            return False
        tool = name.removeprefix(prefix)
        readable = {"case_overview", "checks_list", "findings_list", "doc_get_fields", "doc_get_text",
                    "evidence_get", "conditions_get", "policy_search", "decisions_list"}
        writable = {"rules_run", "semantic_judge", "conditions_save", "findings_annotate",
                    "findings_escalate", "report_draft", "report_render", "policy_propose"}
        if tool not in readable | writable or ("actor" in args and args["actor"] != member):
            return False
        return not (self.committed and tool in {"rules_run", "semantic_judge", "conditions_save"})

    def has_review_findings(self, member: str) -> bool:
        return any(isinstance(packet.get("findings"), list) and packet["findings"]
                   for packet in self.review_packets.get(member, {}).values())

    def capture_tool(self, member: str, name: str, args: dict[str, Any], result: Any) -> None:
        tools = {"rules_run", "semantic_judge", "conditions_get", "evidence_get", "findings_annotate",
                 "doc_get_text", "doc_get_fields"}
        if name.removeprefix("mcp_loan-review_") not in tools or member not in MEMBERS:
            return
        # MCPTool.invoke wraps successful results as {'result': <JSON string>}.
        # Failure objects and arbitrary model text are never accepted as evidence.
        if not isinstance(result, dict) or "result" not in result:
            return
        packet = result["result"]
        if isinstance(packet, str):
            try:
                packet = json.loads(packet)
            except (ValueError, TypeError):
                return
        if not isinstance(packet, dict):
            return
        key = name + json.dumps(args, sort_keys=True, ensure_ascii=False)
        self.review_packets.setdefault(member, {})[key] = packet
        if len(json.dumps(self.review_packets, ensure_ascii=False)) > 120000:
            self.fail("本案复核证据快照超过安全上下文上限")

    def _create_tasks(self, member: str, args: dict[str, Any]) -> bool:
        tasks = args.get("tasks")
        if member != LEADER or self.created or self.committed or not isinstance(tasks, list) or len(tasks) != 4:
            return False
        if any(not isinstance(t, dict) for t in tasks):
            return False
        if {t.get("task_id") for t in tasks} != set(TASKS):
            return False
        for task in tasks:
            task_id = task["task_id"]
            assignee, deps = TASKS[task_id]
            if (task.get("assignee") != assignee or task.get("depends_on", []) != deps
                    or task.get("depended_by", []) or task.get("max_review_rounds", 2) != 2):
                return False
            reviews = task.get("reviewer", [])
            types = ["verifier", "challenger"] if task_id == "payment" else ["verifier"]
            if (not isinstance(reviews, list) or len(reviews) != len(types)
                    or any(not isinstance(r, dict) for r in reviews)
                    or sorted(r.get("type", "") for r in reviews) != sorted(types)):
                return False
            if any(r.get("reviewer_id", r["type"] + "_1") != r["type"] + "_1" for r in reviews):
                return False
        self.created = True
        return True
