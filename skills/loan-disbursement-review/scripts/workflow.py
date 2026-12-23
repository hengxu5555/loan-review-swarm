"""放款审核 SwarmFlow 编排（备选方案 B）。

主方案是主审驱动的 Agent Team（Swarm Skill + 任务板）。若 ORC-T1 冒烟发现主审不能稳定遵守任务图，
改用本脚本：任务图写死在代码里，每一步仍由智能体（单次 worker）执行，工具与 Skill 不变。

约束（SwarmFlow 加载器强制）：META 必须是纯字面量；入口 async def run(args)；
禁止 time/random/datetime/uuid 等非确定调用；不要在推导式里写 lambda: agent(...)。
通过真实 SDK 加载器与 MockBackend 的检查只证明流程结构，不代表真实模型、MCP 或人审已执行。
"""

from typing import Literal

from pydantic import BaseModel, Field

META = {
    "name": "loan_review",
    "description": "对公贷款放款审核：录入、批复条件、并行审查、条件收尾、人工裁决、意见书",
    "phases": [
        {"title": "单据录入", "description": "doc_clerk 分类并录入全部单据"},
        {"title": "批复条件", "description": "condition_analyst 拆解条件，C-APR-001/003"},
        {"title": "并行审查", "description": "材料齐全、合同一致性、用途与受托支付"},
        {"title": "条件收尾", "description": "C-APR-002"},
        {"title": "人工裁决", "description": "放款审核员裁决待定项"},
        {"title": "意见书", "description": "记录裁决、出具意见书"},
    ],
}


class StepResult(BaseModel):
    task_id: str
    status: Literal["completed", "blocked"] = "completed"
    summary: str = Field(description="按协议 P2 格式书写的任务结果")
    open_findings: list[str] = Field(default_factory=list, description="本步骤产生的不符/提示/待人工结论短号")
    suspect_extraction: list[str] = Field(default_factory=list)


class PendingList(BaseModel):
    items: list[str] = Field(default_factory=list, description="待裁决结论短号")
    message: str = Field(default="", description="按协议 P5 格式写给审核员的待裁决清单")


class Decision(BaseModel):
    finding: str
    action: Literal["CONFIRM", "OVERRIDE_PASS", "OVERRIDE_FAIL", "REQUEST_DOCS"]
    comment: str
    promote_to_policy: bool = False


class Adjudication(BaseModel):
    decisions: list[Decision] = Field(default_factory=list)


class DecisionRecordResult(BaseModel):
    status: Literal["recorded", "awaiting_human", "blocked"]
    recorded: int = Field(ge=0)
    stale_checks: list[str] = Field(default_factory=list)


class ReportResult(BaseModel):
    verdict_text: str
    report_path: str
    summary: str


def _task(args, role: str, task_id: str, goal: str, scope: str) -> str:
    # The trusted wrapper supplies canonical role+protocol prompts and chief task cards.
    # No filesystem or business IO belongs inside the deterministic workflow script.
    content = args["tasks"].get(task_id)
    if content is not None:
        # Flow has no temporary reviewers. Keep every business requirement,
        # but omit the Team-only handoff appendix.
        content = content.partition("\n团队复核材料：")[0]
        # Translate only the fixed task card. Human decisions arrive in goal,
        # and must be passed through verbatim even when quoting tool names.
        content = content.replace("完成方式：member_complete_task，result 按 P2 格式",
                                  "完成方式：返回本节点 JSON，summary 按 P2 格式")
    if content is None:
        content = (
            f"【任务】{task_id} 案件 {args['case_id']}\n目标：{goal}\n范围：{scope}\n"
            "仅使用本案真实工具返回；未知、失败与未取得确认不得记为完成。"
        )
    return (
        args["role_prompts"][role]
        + "\n\n"
        + content
        + "\n"
        + goal
        + f"\n工具调用的 actor 填 {role}。仅按本节点 schema 输出。若有 task_id，填写 {task_id}，"
        "summary 使用协议 P2，实际停止则 status=blocked。"
    )


def _complete(result, task_id):
    if result is None or result.task_id != task_id or result.status != "completed":
        raise ValueError(f"任务 {task_id} 尚未完成，停止后续阶段")


async def run(args):
    from swarmflow import agent, human, parallel, phase

    case_id = args["case_id"]

    phase("单据录入")
    docs = await agent(
        _task(args, "doc_clerk", "docs", "对全部单据分类并录入字段，合同类单据做签章检查", "全部单据"),
        schema=StepResult,
        label="docs",
        phase="单据录入",
    )
    _complete(docs, "docs")

    phase("批复条件")
    cond = await agent(
        _task(
            args, "condition_analyst", "cond", "拆解批复条件并保存；运行 C-APR-001、C-APR-003", "C-APR-001、C-APR-003"
        ),
        schema=StepResult,
        label="cond",
        phase="批复条件",
    )
    _complete(cond, "cond")

    phase("并行审查")
    completeness, contract, payment = await parallel(
        [
            lambda: agent(
                _task(args, "completeness_reviewer", "completeness", "完成材料齐全与有效性审查", "C-DOC-001/002/003"),
                schema=StepResult,
                label="completeness",
                phase="并行审查",
            ),
            lambda: agent(
                _task(
                    args, "contract_reviewer", "contract", "完成合同一致性、版本与签章审查", "C-CON-001~005、C-DATE-002"
                ),
                schema=StepResult,
                label="contract",
                phase="并行审查",
            ),
            lambda: agent(
                _task(args, "payment_reviewer", "payment", "完成用途、发票与受托支付审查", "C-USE-001~007、C-DATE-001"),
                schema=StepResult,
                label="payment",
                phase="并行审查",
            ),
        ]
    )
    _complete(completeness, "completeness")
    _complete(contract, "contract")
    _complete(payment, "payment")

    phase("条件收尾")
    cond_close = await agent(
        _task(args, "condition_analyst", "cond_close", "运行 C-APR-002 并处理异常条件", "C-APR-002"),
        schema=StepResult,
        label="cond_close",
        phase="条件收尾",
    )
    _complete(cond_close, "cond_close")

    phase("人工裁决")
    pending = await agent(
        _task(
            args,
            "chief_reviewer",
            "pending",
            "先调用 report_draft 建立草稿和人工队列；覆盖不完整时停止并交对应owner补齐。"
            "再结合 case_overview 人工队列和 finding_detail 整理全部待人工项（含仍为fail的升级项），按 P5 给出清单",
            "全部结论",
        ),
        schema=PendingList,
        label="pending",
        phase="人工裁决",
    )
    if pending is None:
        raise ValueError("主审未返回完整待办清单")
    decisions = Adjudication()
    refreshes = []
    if pending is not None and pending.items:
        answer = await human(pending.message, schema=Adjudication, label="放款审核员", phase="人工裁决")
        if answer is None:
            return {"case_id": case_id, "status": "awaiting_human", "report": None}
        if len(answer.decisions) != len(pending.items) or {item.finding for item in answer.decisions} != set(
            pending.items
        ):
            raise ValueError("人工答复未逐项对应待办，不记录裁决")
        decisions = answer
        recorded = await agent(
            _task(
                args,
                "chief_reviewer",
                "record_decisions",
                "逐条 decision_record 记录以下答复，comment 照录，每条必须经运行时真实确认。"
                "确认被拒则停止并返回awaiting_human，不自动重试。需要沉淀的只policy_propose，不激活。"
                "完成后case_overview读取stale_checks，不自行运行别人的检查。答复：" + decisions.model_dump_json(),
                "人工裁决与检查新鲜度",
            ),
            schema=DecisionRecordResult,
            label="record_decisions",
            phase="人工裁决",
        )
        if recorded is None or recorded.status != "recorded" or recorded.recorded != len(decisions.decisions):
            return {"case_id": case_id, "status": "awaiting_human", "report": None}
        for check_id in recorded.stale_checks:
            if check_id not in args["check_tasks"]:
                raise ValueError("工具返回未识别的过期检查，停止刷新")
        for task_id in ("cond", "completeness", "contract", "payment", "cond_close"):
            checks = [cid for cid in recorded.stale_checks if args["check_tasks"][cid] == task_id]
            if checks:
                refreshed = await agent(
                    _task(
                        args,
                        args["task_roles"][task_id],
                        task_id,
                        "人工裁决后工具提示源结论变化。本次只刷新这些stale_checks，不重跑其他已裁决项："
                        + ", ".join(checks)
                        + "。异常按工具当前结果保留，失败则status=blocked。",
                        ", ".join(checks),
                    ),
                    schema=StepResult,
                    label="refresh_" + task_id,
                    phase="条件收尾",
                )
                _complete(refreshed, task_id)
                refreshes.append(refreshed.model_dump())

    phase("意见书")
    report = await agent(
        _task(
            args,
            "chief_reviewer",
            "report",
            "人工裁决已单独记录；不要重复decision_record。先report_draft再report_render，只导出草稿。"
            "若仍有stale_checks或新人工待办，停止并说明缺口，不伪造完成。不得调用report_finalize。",
            "意见书",
        ),
        schema=ReportResult,
        label="report",
        phase="意见书",
    )
    if report is None:
        raise ValueError("未取得意见书结果，不能标记流程完成")
    return {
        "case_id": case_id,
        "steps": [
            s.model_dump() if s is not None else None for s in (docs, cond, completeness, contract, payment, cond_close)
        ],
        "decisions": decisions.model_dump(),
        "refreshes": refreshes,
        "report": report.model_dump() if report is not None else None,
    }
