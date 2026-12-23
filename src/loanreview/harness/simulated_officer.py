"""Explicit synthetic officer for evaluation; never installed as a production default."""

from collections.abc import Callable
from typing import Any

from loanreview.harness.observability import digest
from loanreview.harness.officer import HumanResponse, Interaction
from loanreview.schemas.evaluation import OfficerAnswer


class SimulatedOfficer:
    def __init__(self, truth: dict[str, Any], state_provider: Callable[[], dict[str, Any]]) -> None:
        if truth.get("synthetic") is not True:
            raise ValueError("模拟审核员只接受明确标记 synthetic 的评测答案")
        self.answers = [OfficerAnswer.model_validate(item) for item in truth.get("officer_answers", [])]
        self.expected = {item["check_id"]: item for item in truth.get("expected_findings", [])}
        self.state_provider = state_provider
        self.reviewer = "synthetic 标注审核员"
        self.replied: dict[str, dict[str, Any]] = {}
        self.used: set[str] = set()
        self.unmatched: set[str] = set()
        self.responses: list[dict[str, Any]] = []
        self._last_reply = ""
        self._finalize_snapshot: str | None = None

    @staticmethod
    def _findings(state: dict[str, Any]) -> list[dict[str, Any]]:
        return state.get("current_findings", state.get("findings", []))

    def _answer(self, finding: dict[str, Any], findings: list[dict[str, Any]]) -> OfficerAnswer | None:
        candidates = []
        for answer in self.answers:
            if answer.check_id != finding["check_id"]:
                continue
            if answer.subject_key is not None and answer.subject_key != finding.get("subject_key"):
                continue
            if answer.match and answer.match not in " ".join(str(finding.get(k, "")) for k in ("title", "message")):
                continue
            if (answer.subject_key is None and not answer.all_subjects
                    and sum(row["check_id"] == answer.check_id for row in findings) != 1):
                continue
            candidates.append(answer)
        if candidates:
            return candidates[0] if len(candidates) == 1 else None
        expected = self.expected.get(finding["check_id"])
        if expected is None or expected.get("status") not in {"pass", "fail"}:
            return None
        if expected["status"] == "fail":
            # A check-level failure is not a licence to fail every subject.
            # Match an explicit subject or the unique current abnormal item.
            abnormal = [row for row in findings if row["check_id"] == finding["check_id"]
                        and row["status"] in {"fail", "needs_human"}]
            if expected.get("subject_key"):
                if finding.get("subject_key") != expected["subject_key"]:
                    return None
            elif len(abnormal) != 1:
                return None
        passed = expected["status"] == "pass"
        action = "OVERRIDE_PASS" if passed else "OVERRIDE_FAIL"
        if not passed and finding["check_id"] in {"C-DOC-001", "C-DOC-002", "C-USE-003"}:
            action = "REQUEST_DOCS"
        return OfficerAnswer(check_id=finding["check_id"], subject_key=finding.get("subject_key"),
            action=action, comment=f"synthetic 标注审核员：按独立场景标注，{finding['check_id']}"
            + ("符合要求。" if passed else "存在不符，请按标注补充材料或核验。"))

    async def reply(self, state: dict[str, Any]) -> str | None:
        # The SDK-provided text is not an authority. Read durable current state.
        state = self.state_provider()
        findings = self._findings(state)
        pending = {(item["check_id"], item.get("subject_key")) for item in state.get("pending", [])}
        lines = []
        for finding in findings:
            if finding["status"] != "needs_human" and (finding["check_id"], finding.get("subject_key")) not in pending:
                continue
            fid = finding["finding_id"]
            answer = self._answer(finding, findings)
            if answer is None:
                self.unmatched.add(fid)
                lines.append(f"F{fid[:8]}：请补充说明后再议；本模拟标注没有对应裁决。")
                continue
            choice = {"action": answer.action, "comment": answer.comment,
                      "promote_to_policy": answer.promote_to_policy}
            self.replied[fid] = {**choice, "snapshot": digest(finding)}
            lines.append(f"F{fid[:8]}：{answer.action}，理由：{answer.comment}"
                         + ("；沉淀为口径。" if answer.promote_to_policy else "。"))
        if not lines and state.get("status") == "drafted" and not pending and state.get("report"):
            self._finalize_snapshot = digest(state["report"])
            lines.append("synthetic 标注审核员：已无待办，确认本合成评测报告定稿。")
        response = "\n".join(lines)
        if not response or response == self._last_reply:
            return None
        self._last_reply = response
        return response

    async def adjudicate(self, state: dict[str, Any]) -> dict[str, Any] | None:
        """Typed Flow answer from independent labels; no model-parsed human text."""
        await self.reply(state)
        current = self.state_provider()
        pending = {(item["check_id"], item.get("subject_key")) for item in current.get("pending", [])}
        decisions = []
        for finding in self._findings(current):
            if finding["status"] != "needs_human" and (finding["check_id"], finding.get("subject_key")) not in pending:
                continue
            fid = finding["finding_id"]
            choice = self.replied.get(fid)
            if choice is None or choice["snapshot"] != digest(finding):
                return None
            decisions.append({"finding": f"F{fid[:8]}", **{
                key: choice[key] for key in ("action", "comment", "promote_to_policy")}})
        return {"decisions": decisions}

    async def confirm(self, request: Interaction) -> HumanResponse:
        allowed = False
        state = self.state_provider()
        name, args = request.tool_name.removeprefix("mcp_lr_"), request.arguments
        if request.interaction_id not in self.used and args.get("actor") == "chief_reviewer":
            if name == "decision_record" and args.get("case_id") == state.get("case_id"):
                identifier = str(args.get("finding_id", ""))
                matches = [f for f in self._findings(state) if identifier == f["finding_id"]
                           or (identifier.startswith("F") and len(identifier) >= 5
                               and f["finding_id"].startswith(identifier[1:]))]
                if len(matches) == 1:
                    finding = matches[0]
                    prior = self.replied.get(finding["finding_id"])
                    if prior is not None:
                        allowed = prior["snapshot"] == digest(finding) and all(
                            args.get(key, False if key == "promote_to_policy" else None) == prior[key]
                            for key in ("action", "comment", "promote_to_policy"))
            elif name == "policy_activate":
                policies = [p for p in state.get("policies", []) if p["policy_id"] == args.get("policy_id")]
                if len(policies) == 1 and policies[0].get("status") == "PROPOSED":
                    ids = set(policies[0].get("source_decision_ids", []))
                    decisions = [d for d in state.get("decisions", []) if d.get("decision_id") in ids]
                    allowed = bool(ids) and len(decisions) == len(ids) and all(
                        d.get("case_id") == state["case_id"] and d.get("promote_to_policy") is True
                        and d.get("finding_id") in self.replied
                        and self.replied[d["finding_id"]]["promote_to_policy"] is True
                        and d.get("comment") == self.replied[d["finding_id"]]["comment"]
                        for d in decisions)
            elif name == "report_finalize":
                allowed = self._finalize_snapshot == digest(state.get("report")) \
                    and args.get("case_id") == state.get("case_id") \
                    and state.get("status") == "drafted" and not state.get("pending") \
                    and bool(state.get("report"))
        self.used.add(request.interaction_id)
        self.responses.append({"interaction_id": request.interaction_id, "tool_call_id": request.tool_call_id,
                               "tool_name": name, "approved": allowed, "args_sha": digest(args), "synthetic": True})
        return HumanResponse(request.interaction_id, allowed, self.reviewer,
                             "合成标注逐项一致" if allowed else "未匹配已答复标注、状态变化或重复确认，拒绝执行")
