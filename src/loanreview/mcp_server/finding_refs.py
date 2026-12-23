"""Resolve only unique references to current case findings."""

from loanreview.mcp_server.envelope import AgentToolError
from loanreview.schemas import Finding


def resolve_finding(findings: list[Finding], identifier: str) -> Finding:
    exact = [finding for finding in findings if finding.finding_id == identifier]
    matches = exact or [finding for finding in findings if identifier.startswith("F") and len(identifier) >= 4
                        and finding.finding_id.startswith(identifier[1:])]
    if len(matches) != 1:
        raise AgentToolError("E_CONFLICT", "结论短号不唯一、已更新或不属于本案",
                             "重新调用findings_list，使用当前完整finding_id重试。")
    return matches[0]
