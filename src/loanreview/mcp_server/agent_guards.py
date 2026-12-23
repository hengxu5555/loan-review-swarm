"""Six-role visibility is loaded from role cards; transport identity is independent."""

from dataclasses import dataclass

from loanreview.mcp_server.envelope import AgentToolError
from loanreview.rules import registry

AGENT_ROLES = {
    "chief_reviewer",
    "doc_clerk",
    "condition_analyst",
    "completeness_reviewer",
    "contract_reviewer",
    "payment_reviewer",
}
ASK_TOOLS = {"decision_record", "policy_activate", "report_finalize"}
WRITE_ROLES = {
    **dict.fromkeys(
        [
            "case_open",
            "decision_record",
            "policy_propose",
            "policy_activate",
            "report_draft",
            "report_render",
            "report_finalize",
        ],
        frozenset({"chief_reviewer"}),
    ),
    **dict.fromkeys(["doc_classify", "fields_submit"], frozenset({"doc_clerk"})),
    "seal_inspect": {"doc_clerk", "contract_reviewer"},
    "conditions_submit": {"condition_analyst"},
    **dict.fromkeys(["checks_run", "semantic_judge"], AGENT_ROLES - {"chief_reviewer", "doc_clerk"}),
    **dict.fromkeys(["finding_annotate", "finding_escalate"], AGENT_ROLES - frozenset({"doc_clerk"})),
}


@dataclass(frozen=True)
class AgentPrincipal:
    actor: str
    case_id: str
    run_id: str

    def require(self, case_id: str, actor: str | None = None) -> None:
        if self.actor not in AGENT_ROLES or self.case_id != case_id or (actor is not None and actor != self.actor):
            raise AgentToolError("E_ACTOR", "调用身份与绑定案件/角色不一致", "使用本次运行分配的角色凭据和案件号。")


def role_tools(role: str) -> set[str]:
    from loanreview.harness.roles import load_role

    if role not in AGENT_ROLES:
        raise ValueError("未知角色")
    return set(load_role(role).tools)


def require_actor(tool: str, actor: str, check_ids: list[str] | None = None) -> None:
    if actor not in AGENT_ROLES or actor not in WRITE_ROLES.get(tool, AGENT_ROLES):
        raise AgentToolError("E_ACTOR", "此角色无权调用该工具", "请交由角色卡中负责此操作的成员处理。")
    for cid in check_ids or []:
        spec = registry.all_specs().get(cid)
        if spec is None:
            raise AgentToolError("E_INVALID", "未知检查项", "先调用checks_list查看有效检查编号。")
        if spec.owner_role != actor:
            raise AgentToolError("E_ACTOR", "不能运行其他成员负责的检查", f"请交由{spec.owner_role}运行{cid}。")
