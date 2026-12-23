"""Opt-in localhost acceptance fixture: actual tools and browser approvals, no models.

This module is never imported by the production app. Use only an isolated new
LR_ACCEPTANCE_HOME. Digital synthetic pages are read by the labelled script;
no truth files are read and no extraction/model-quality claim is made.
"""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

from loanreview.harness.roles import REPO, ROLE_IDS
from loanreview.harness.run_case import RunResult
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.agent_service import AgentReviewService
from loanreview.rules.registry import all_specs
from loanreview.store.agent_store import begin_agent_run
from loanreview.web.app import create_app as production_app
from loanreview.web.config import WebSettings
from scripts.agent_service_smoke import ScriptedTeam, record_materials


class BoundScript(ScriptedTeam):
    def __init__(self, context, loop):
        self.context, self.loop = context, loop
        self.repo, self.case_id = context.repo, context.case_id
        self.run_id = begin_agent_run(self.repo, self.case_id).run_id
        self.service = AgentReviewService(self.repo)
        self.principals = {role: AgentPrincipal(role, self.case_id, self.run_id) for role in ROLE_IDS}
        self.calls = 0

    def invoke(self, role, tool, args, *, approve=False, nonce=None):
        if approve or nonce:
            raise ValueError("脚本执行器不得自动签发人审，必须经浏览器确认接口")
        args = self.arguments(role, tool, args)
        self.calls += 1
        call_id = f"scripted-{self.run_id}-{self.calls}"

        async def emit(kind, title, data):
            self.context.manager.emit(
                self.context.record,
                kind,
                title,
                {
                    "member_name": role,
                    "tool_name": tool,
                    "call_id": call_id,
                    "execution": "scripted_real_tools",
                    **data,
                },
            )

        asyncio.run_coroutine_threadsafe(emit("tool_call", f"调用 {tool}", {}), self.loop).result()
        result = self.service.dispatch(tool, args, principal=self.principals[role], raw_args=args)
        data = result.get("data", {})
        rejected = data.get("rejected", []) if isinstance(data, dict) else []
        outcome = {
            "ok": result["ok"],
            "code": result.get("error", {}).get("code"),
            "message": result.get("error", {}).get("message"),
            "hint": result.get("error", {}).get("hint"),
        }
        if tool == "fields_submit":
            outcome.update(
                accepted_count=len(data.get("accepted", [])), rejected_count=len(rejected), rejected=rejected
            )
        asyncio.run_coroutine_threadsafe(
            emit(
                "tool_result", "字段提交被拒收" if rejected else f"{tool} {'完成' if result['ok'] else '拒绝'}", outcome
            ),
            self.loop,
        ).result()
        return result

    def initial(self):
        self.call("chief_reviewer", "case_open", path=str(self.context.case_dir))
        record_materials(self)
        conditions = []
        for candidate in self.call("condition_analyst", "conditions_candidates")["paragraphs"]:
            safe = bool(re.fullmatch(r"(?:放款前)?(?:须|需|应)?提供(?:股东会|董事会)决议", candidate["text"]))
            conditions.append(
                {
                    "text": candidate["text"],
                    "refs": candidate["refs"],
                    "confidence": 1.0 if safe else 0.5,
                    "category": "documents" if safe else "pre_disbursement",
                    "required_doc_types": ["board_resolution"] if safe else [],
                    "bound_check_id": "C-DOC-002" if safe else None,
                }
            )
        self.call("condition_analyst", "conditions_submit", conditions=conditions)
        for check in sorted(all_specs().values(), key=lambda item: item.check_id == "C-APR-002"):
            if check.kind.value == "deterministic":
                self.call(check.owner_role, "checks_run", check_ids=[check.check_id])
            else:
                self.call(check.owner_role, "semantic_judge", check_id=check.check_id)
        target = next(item for item in self.findings() if item["check_id"] == "C-USE-002")
        if not target.get("policy_refs"):
            self.call(
                "payment_reviewer",
                "finding_escalate",
                finding_id=target["finding_id"],
                question=("synthetic 脚本主动追加人工复核，用于验证单笔裁决与口径审批协议；不声称模型发现异常。"),
            )
        self.draft()

    def draft(self):
        self.call("condition_analyst", "semantic_judge", check_id="C-APR-002")
        self.call(
            "chief_reviewer",
            "report_draft",
            summary=(
                "synthetic 脚本角色＋真实业务工具的本地界面验收。未调用模型；未知项保留人工，"
                "任何裁决均经本次浏览器/测试客户端逐项确认，不代表真实业务审核。"
            ),
        )


async def scripted_executor(context):
    loop = asyncio.get_running_loop()
    team = await asyncio.to_thread(BoundScript, context, loop)
    from loanreview.web.manager import owned_thread

    await owned_thread(team.initial)
    while context.repo.detail(context.case_id).case.pending_count:
        await context.officer.reply({"message": "脚本测试：请逐项人工处理后发送继续，刷新受影响检查与草稿。"})
        await owned_thread(team.draft)
    return RunResult(
        "awaiting_human",
        context.case_id,
        team.run_id,
        "脚本测试已完成工具检查；意见书仍需审核员确认定稿。",
        model_executed=False,
    )


def acceptance_app(home: Path, *, password="synthetic-browser-validation"):
    return production_app(
        WebSettings(
            _env_file=None,
            home=home,
            access_password=password,
            samples_dir=REPO / "data",
            daily_runs=1000,
            test_mode=True,
        ),
        runtime=None,
        executor=scripted_executor,
    )


def create_app():
    home = Path(os.environ["LR_ACCEPTANCE_HOME"]).expanduser().resolve()
    if "var" not in home.parts or not home.name.startswith("web-acceptance-"):
        raise ValueError("仅允许 var 下专用 web-acceptance-* 隔离目录")
    home.mkdir(parents=True, exist_ok=True)
    (home / "TEST-INJECTED-NO-MODELS").write_text("Local scripted acceptance, not production or model evidence.\n")
    return acceptance_app(home)
