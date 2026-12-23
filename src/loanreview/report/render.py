"""Evidence-bearing opinions are derived from current findings, never model verdicts."""

from collections import Counter
from typing import Literal

from loanreview.schemas import DocType, Finding, HumanDecision, MissingDoc, ReviewReport, Verdict, derive_verdict

VERDICTS = {
    Verdict.APPROVE: "建议放款",
    Verdict.APPROVE_AFTER_DOCS: "补件后放款",
    Verdict.REJECT: "不予放款",
    Verdict.ESCALATE: "提交人工",
}
STATUSES = {"pass": "通过", "fail": "不符", "warn": "提示", "needs_human": "待人工", "not_applicable": "不适用"}


def render_report(
    case_id: str,
    findings: list[Finding],
    decisions: list[HumanDecision],
    summary: str = "",
    *,
    unresolved_escalations: bool = False,
    orchestration: Literal["pipeline", "swarm"] = "pipeline",
) -> ReviewReport:
    from loanreview.rules import registry

    verdict = derive_verdict(findings, registry.all_specs(), unresolved_escalations=unresolved_escalations)
    counts = Counter(f.status.value for f in findings)
    if not summary:
        summary = (
            f"已形成 {len(findings)} 条检查结论，不符 {counts['fail']} 条、"
            f"待人工 {counts['needs_human']} 条。建议：{VERDICTS[verdict]}。"
        )
    report = ReviewReport(
        case_id=case_id,
        verdict=verdict,
        summary=summary,
        findings=findings,
        policies_applied=sorted({p for f in findings for p in f.policy_refs}),
        human_decisions=[d.decision_id for d in decisions],
        orchestration=orchestration,
    )
    for finding in findings:
        if finding.status.value != "fail":
            continue
        if finding.check_id in {"C-DOC-001", "C-DOC-002"} or (finding.expected or "").startswith("补充材料："):
            dt = next((dt for dt in DocType if dt.value in finding.subject_key), DocType.OTHER)
            report.missing_docs.append(
                MissingDoc(doc_type=dt, reason=finding.expected or finding.message, check_id=finding.check_id)
            )
    lines = [
        f"# 放款审核意见书 · {case_id}",
        "",
        "> 模拟数据 · 仅供测试；本意见不触发真实放款。",
        "",
        f"**结论：{VERDICTS[verdict]}**",
        "",
        summary,
        "",
        "## 检查结果",
        "",
    ]
    for finding in findings:
        lines.extend(
            [
                f"### {finding.check_id} {finding.title} · {STATUSES[finding.status.value]}",
                "",
                finding.message,
                f"对象：{finding.subject_key}；来源：{finding.producer.kind}/{finding.producer.name}",
                "",
            ]
        )
        if finding.expected:
            lines.extend([f"待补或预期：{finding.expected}", ""])
        for ev in finding.evidence:
            lines.extend([f"- 证据 `{ev.ref or ev.doc_id}` 第 {ev.page} 页：{ev.text}", ""])
    lines.extend(["## 待补材料", ""])
    lines.extend(f"- {doc.reason}（{doc.check_id}）" for doc in report.missing_docs)
    lines.extend(["", "## 人工裁决记录", ""])
    for decision in decisions:
        lines.extend([f"- {decision.reviewer} / {decision.action}：{decision.comment}", ""])
    report.markdown = "\n".join(lines)
    return report
