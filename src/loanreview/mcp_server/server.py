"""HTTP MCP entry point. Each token is bound to one case and one role."""

from collections.abc import Callable
from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth.auth import AccessToken, TokenVerifier
from fastmcp.server.dependencies import get_access_token

from loanreview.mcp_server.guards import Principal
from loanreview.mcp_server.service import ReviewTools
from loanreview.rules import registry
from loanreview.schemas import ApprovalCondition
from loanreview.store.repository import Repository
from loanreview.store.swarm_store import resolve, routed


def create_server(repo: Repository, tokens: dict[str, Principal] | None = None, *, dynamic: bool = False) -> FastMCP:
    tokens = tokens or {}
    if (not tokens and not dynamic) or any(len(key) < 32 for key in tokens):
        raise ValueError("MCP需要至少32字符的能力令牌，且绑定单一案件和角色")

    def identity(token: str) -> Principal | None:
        return tokens.get(token) or (resolve(repo, token) if dynamic else None)

    class ScopedVerifier(TokenVerifier):
        async def verify_token(self, token: str) -> AccessToken | None:
            principal = identity(token)
            if principal is None:
                return None
            return AccessToken(token=token, client_id=principal.actor, scopes=[f"case:{principal.case_id}"])

    mcp = FastMCP("loan-review", auth=ScopedVerifier())

    def service() -> ReviewTools:
        token = get_access_token()
        if token is None:
            raise ToolError("缺少已验证的MCP令牌")
        principal = identity(token.token)
        if principal is None:
            raise ToolError("无效的MCP身份")
        return ReviewTools(routed(repo, principal), principal, audit_repo=repo)

    def call(name: str, operation: Callable[[ReviewTools], Any]) -> Any:
        tools = service()
        try:
            result = operation(tools)
        except (PermissionError, KeyError, ValueError) as exc:
            tools.audit(name, False, type(exc).__name__)
            raise ToolError(str(exc)) from None
        tools.audit(name, True)
        return result

    @mcp.tool
    def case_overview(case_id: str) -> dict[str, Any]:
        """读取当前绑定案件。不能访问其他案件。"""

        def run(tools: ReviewTools):
            tools.principal.require(case_id)
            return tools.repo.detail(case_id).model_dump(mode="json")

        return call("case_overview", run)

    @mcp.tool
    def checks_list(owner: str | None = None) -> dict[str, Any]:
        """列出检查目录及职责。不能修改规则。"""

        def run(tools: ReviewTools):
            items = [
                s.model_dump(mode="json")
                for s in registry.all_specs().values()
                if owner is None or s.owner_role == owner
            ]
            return {"count": len(items), "items": items}

        return call("checks_list", run)

    @mcp.tool
    def findings_list(
        case_id: str, only_open: bool = False, group: str | None = None, offset: int = 0, limit: int = 50
    ) -> dict[str, Any]:
        """读取当前结论。不能读取其他案件。"""

        def run(tools: ReviewTools):
            tools.principal.require(case_id)
            items = [
                f.model_dump(mode="json")
                for f in tools.repo.findings(case_id)
                if (not only_open or f.status.value in {"fail", "warn", "needs_human"})
                and (group is None or registry.all_specs()[f.check_id].group == group)
            ]
            return tools.page(items, offset, limit)

        return call("findings_list", run)

    @mcp.tool
    def rules_run(case_id: str, actor: str, check_ids: list[str]) -> dict[str, Any]:
        """运行本角色的确定性检查。不能通过自报actor越权。"""
        return call("rules_run", lambda tools: tools.rules_run(case_id, actor, check_ids))

    @mcp.tool
    def semantic_judge(case_id: str, actor: str, check_id: str) -> dict[str, Any]:
        """运行本地保守语义或视觉检查。未配置模型的判断转人工。"""
        return call("semantic_judge", lambda tools: tools.rules_run(case_id, actor, [check_id], semantic=True))

    @mcp.tool
    def findings_annotate(finding_id: str, actor: str, note: str) -> dict[str, Any]:
        """追加调查说明。不能改变状态。"""
        return call("findings_annotate", lambda tools: tools.annotate(finding_id, actor, note).model_dump(mode="json"))

    @mcp.tool
    def findings_escalate(finding_id: str, actor: str, reason: str) -> dict[str, Any]:
        """将事项升级人工。BLOCKER失败保留失败并加入人工队列。"""
        return call(
            "findings_escalate", lambda tools: tools.escalate(finding_id, actor, reason).model_dump(mode="json")
        )

    @mcp.tool
    def conditions_save(case_id: str, actor: str, conditions: list[ApprovalCondition]) -> dict[str, int]:
        """保存批复条件。只接受本案批复可核实的原文证据。"""
        return call("conditions_save", lambda tools: tools.conditions_save(case_id, actor, conditions))

    @mcp.tool
    def doc_get_fields(doc_id: str, offset: int = 0, limit: int = 50) -> dict[str, Any]:
        """读取本案抽取字段和证据，最多50条；不能跨案。"""
        return call("doc_get_fields", lambda tools: tools.doc_get_fields(doc_id, offset, limit))

    @mcp.tool
    def doc_get_text(doc_id: str, page: int, offset: int = 0, limit: int = 50) -> dict[str, Any]:
        """读取本案单页原文与坐标，最多8000字；不能跨案。"""
        return call("doc_get_text", lambda tools: tools.doc_get_text(doc_id, page, offset, limit))

    @mcp.tool
    def evidence_get(finding_id: str) -> dict[str, Any]:
        """读取结论及原文上下文；不能构造证据或跨案。"""
        return call("evidence_get", lambda tools: tools.evidence_get(finding_id))

    @mcp.tool
    def conditions_get(case_id: str) -> dict[str, Any]:
        """读取批复条件候选段落；仅条件解析员可以调用。"""
        return call("conditions_get", lambda tools: tools.conditions_get(case_id))

    @mcp.tool
    def policy_search(check_id: str, offset: int = 0, limit: int = 50) -> dict[str, Any]:
        """读取冻结的生效口径；不能使口径生效或修改口径。"""
        return call("policy_search", lambda tools: tools.policy_search(check_id, offset, limit))

    @mcp.tool
    def decisions_list(case_id: str, offset: int = 0, limit: int = 50) -> dict[str, Any]:
        """读取本案人工裁决；不能代替人工做出裁决。"""
        return call("decisions_list", lambda tools: tools.decisions_list(case_id, offset, limit))

    @mcp.tool
    def policy_propose(decision_id: str, actor: str) -> dict[str, Any]:
        """从已保存的人审裁决起草精确口径；不能自动生效。"""
        return call("policy_propose", lambda tools: tools.policy_propose(decision_id, actor))

    @mcp.tool
    def report_draft(case_id: str, actor: str, summary: str) -> dict[str, Any]:
        """主审起草意见书。结论只能由规则推导，不能由摘要指定。"""
        return call("report_draft", lambda tools: tools.report_draft(case_id, actor, summary))

    @mcp.tool
    def report_render(case_id: str, actor: str) -> dict[str, Any]:
        """主审读取渲染的意见书。不能触发定稿。"""
        return call("report_render", lambda tools: tools.report_draft(case_id, actor, ""))

    return mcp
