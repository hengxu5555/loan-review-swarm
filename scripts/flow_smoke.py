"""Exercise the real SDK SwarmFlow loader with scripted MockBackend fixtures, offline."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from openjiuwen.agent_teams.workflow.engine import MockBackend, run_workflow

from loanreview.harness.roles import REPO, build_prompt, load_all, load_task_graph
from loanreview.rules import registry

FLOW = REPO / "flows/loan_review.py"


def workflow_args(case_id: str) -> dict:
    tasks = load_task_graph()
    owner_tasks = {task["assignee"]: task["task_id"] for task in tasks if task["task_id"] != "cond_close"}
    return {
        "case_id": case_id,
        "tasks": {task["task_id"]: task["content"].replace("<case_id>", case_id) for task in load_task_graph()},
        "role_prompts": {key: build_prompt(card, inline_skill=True) for key, card in load_all().items()},
        "task_roles": {task["task_id"]: task["assignee"] for task in tasks},
        "check_tasks": {
            cid: "cond_close" if cid == "C-APR-002" else owner_tasks[spec.owner_role]
            for cid, spec in registry.all_specs().items()
        },
    }


def fixtures(*, with_human: bool = False) -> dict:
    values = {
        task["task_id"]: {
            "task_id": task["task_id"],
            "status": "completed",
            "summary": "synthetic 流程夹具：未执行模型或业务工具",
            "open_findings": [],
            "suspect_extraction": [],
        }
        for task in load_task_graph()
    }
    values["pending"] = {"items": ["F-SYNTHETIC"] if with_human else [], "message": "synthetic 人审分支夹具"}
    values["放款审核员"] = {
        "decisions": [
            {
                "finding": "F-SYNTHETIC",
                "action": "REQUEST_DOCS",
                "comment": "synthetic 本地流程测试：要求补充证据",
                "promote_to_policy": False,
            }
        ]
    }
    values["report"] = {
        "verdict_text": "synthetic：未执行真实业务检查",
        "report_path": "synthetic-not-a-file",
        "summary": "仅验证流程加载和阶段顺序，不代表报告已导出",
    }
    values["record_decisions"] = {"status": "recorded", "recorded": 1, "stale_checks": []}
    return values


async def smoke(*, with_human: bool = False) -> dict:
    events: list[str] = []
    result = await run_workflow(
        str(FLOW),
        args=workflow_args("C-SYNTHETIC-FLOW"),
        backend=MockBackend(fixtures=fixtures(with_human=with_human)),
        strict=True,
        log_sink=events.append,
    )
    return {
        "profile": "sdk_flow_mock",
        "model_calls": 0,
        "business_tool_calls": 0,
        "result": result,
        "log_lines": len(events),
        "limitations": ["通过 SDK 加载器与 MockBackend；不代表真实模型、业务工具、人审或报告导出已运行。"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-human", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    text = json.dumps(asyncio.run(smoke(with_human=args.with_human)), ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
