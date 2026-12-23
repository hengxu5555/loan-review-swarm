"""Isolated six-role script against real 25-tool services; never a model-quality evaluation."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from loanreview.config import Settings
from loanreview.harness.roles import REPO, ROLE_IDS
from loanreview.mcp_server.agent_guards import AgentPrincipal
from loanreview.mcp_server.agent_service import AgentReviewService
from loanreview.mcp_server.confirmations import issue_tool_confirmation
from loanreview.schemas.tool_io import TOOL_INPUTS
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.models import DecisionRow
from loanreview.store.repository import Repository

TITLES = {
    "授信批复": "credit_approval",
    "借款合同": "loan_contract",
    "保证合同": "guarantee_contract",
    "抵押合同": "mortgage_contract",
    "提款申请书": "drawdown_application",
    "受托支付申请书": "entrusted_payment_application",
    "交易合同": "trade_contract",
    "发票": "invoice",
    "收款人账户信息": "payee_account",
    "收款方营业执照": "payee_license",
    "股东会决议": "board_resolution",
}
# Literal labels on synthetic fixture pages. No values, answers or expected verdicts are encoded here.
ALIASES = {
    "product": ["贷款品种"],
    "purpose": ["批准用途", "提款用途", "借款用途"],
    "term_months_max": ["最长期限月数"],
    "guarantor_names": ["担保人名单"],
    "valid_from": ["有效期起日"],
    "valid_to": ["有效期止日"],
    "rate": ["年利率"],
    "term_months": ["借款期限月数"],
    "drawdown_period_end": ["提款截止日"],
    "contract_no": ["担保合同编号", "交易合同编号"],
    "guarantor_name": ["担保人"],
    "principal_amount": ["主债权金额"],
    "planned_date": ["计划提款日期"],
    "payee_bank": ["收款银行"],
    "buyer_name": ["买方名称"],
    "seller_name": ["卖方名称"],
    "subject": ["交易标的"],
    "amount": ["交易金额"],
    "paid_amount": ["已付金额"],
    "seller_account": ["卖方账号"],
    "name": ["企业名称", "账户名称"],
    "account": ["银行账号"],
    "bank": ["开户银行"],
    "approves_borrowing": ["同意借款"],
    "approves_guarantee": ["同意担保"],
}


class ScriptedTeam:
    def __init__(self, case_dir: Path, output: Path):
        self.output = output
        output.mkdir(parents=True, exist_ok=True)
        self.repo = Repository(
            Settings(
                _env_file=None,
                data_dir=REPO / "data",
                var_dir=output / "var",
                db_url=f"sqlite:///{output}/smoke.db",
                lr_allowed_roots=str(case_dir.parent),
                llm_enabled=False,
                ocr_backend="none",
                demo_seal_detection=False,
            )
        )
        self.case_id = open_agent_case(self.repo, case_dir)
        self.run_id = begin_agent_run(self.repo, self.case_id).run_id
        self.service = AgentReviewService(self.repo)
        self.principals = {role: AgentPrincipal(role, self.case_id, self.run_id) for role in ROLE_IDS}
        self.trace: list[dict[str, Any]] = []
        self.approvals = 0

    def arguments(self, role: str, tool: str, args: dict) -> dict:
        args = dict(args)
        if "case_id" in TOOL_INPUTS[tool].model_fields:
            args.setdefault("case_id", self.case_id)
        if "actor" in TOOL_INPUTS[tool].model_fields:
            args.setdefault("actor", role)
        return args

    def invoke(self, role: str, tool: str, args: dict, *, approve: bool = False, nonce: str | None = None) -> dict:
        args = self.arguments(role, tool, args)
        if approve:
            self.approvals += 1
            nonce = issue_tool_confirmation(
                self.repo,
                self.principals[role],
                tool,
                args,
                f"synthetic-officer-{self.run_id}-{self.approvals}",
                "隔离测试审核员",
            )
        result = self.service.dispatch(
            tool, args, principal=self.principals[role], confirmation_nonce=nonce, raw_args=args
        )
        self.trace.append(
            {
                "role": role,
                "tool": tool,
                "ok": result["ok"],
                "code": result.get("error", {}).get("code"),
                "scripted_human_confirmation": approve,
                "args_sha256": hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest(),
            }
        )
        (self.output / "trajectory.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in self.trace)
        )
        return result

    def call(self, role: str, tool: str, *, approve: bool = False, **args: Any) -> dict:
        result = self.invoke(role, tool, args, approve=approve)
        if not result["ok"]:
            raise AssertionError(f"{role}/{tool}: {result['error']}")
        return result["data"]

    def denied(self, role: str, tool: str, code: str, **args: Any) -> None:
        result = self.invoke(role, tool, args)
        assert result["ok"] is False and result["error"]["code"] == code, result

    def findings(self) -> list[dict]:
        items, offset = [], 0
        while True:
            page = self.call("chief_reviewer", "findings_list", offset=offset)
            for line in page["items"]:
                items.append(self.call("chief_reviewer", "finding_detail", finding_id=line.split()[0]))
            if page["next"] is None:
                return items
            offset = page["next"]

    def decision_count(self) -> int:
        with Session(self.repo.engine) as session:
            return len(session.exec(select(DecisionRow).where(DecisionRow.case_id == self.case_id)).all())


def page_lines(document: dict, text: str) -> list[tuple[str, str]]:
    return [
        (f"{document['doc']}:{match[1]}", match[2]) for match in re.finditer(r"^(L\d+\.\d+) (.+)$", text, re.MULTILINE)
    ]


def form(spec: dict, lines: list[tuple[str, str]]) -> dict:
    key = spec["key"]
    if key == "items":
        items = []
        for ref, line in lines:
            match = re.fullmatch(r"(品名[^：]+)：(.+)", line)
            if not match or "金额" in match[1]:
                continue
            amount = next(((r, t.split("：", 1)[1]) for r, t in lines if t.startswith(match[1] + "含税金额：")), None)
            if amount:
                items.append({"name": match[2], "amount_with_tax": amount[1], "refs": [ref, amount[0]]})
        if items:
            return {"key": key, "value": items, "refs": [ref for item in items for ref in item["refs"]]}
    labels = [spec["label"], *ALIASES.get(key, []), *spec["hints"]]
    for label in labels:
        found = [(ref, line[len(label) + 1 :]) for ref, line in lines if line.startswith(label + "：")]
        if len(found) == 1:
            ref, value = found[0]
            if spec["type"] == "amount":
                uppercase = [(r, text.split("：", 1)[1]) for r, text in lines if text.startswith(label + "（大写）：")]
                if len(uppercase) == 1:
                    return {
                        "key": key,
                        "value": uppercase[0][1],
                        "refs": [ref, uppercase[0][0]],
                        "note": "按字段规格采用原文大写金额，同时保留大小写两行引用",
                    }
            if spec["type"] == "bool":
                if value not in {"是", "否"}:
                    break
                value = value == "是"
            elif spec["type"] == "months":
                value = int(value)
            return {"key": key, "value": value, "refs": [ref]}
    return {"key": key, "value": None, "refs": [], "note": "本地脚本已读完整数字页，未在原文找到该字段标签，保留未知"}


def record_materials(team: ScriptedTeam) -> dict:
    overview = team.call("doc_clerk", "case_overview")
    if overview["next"] is not None:
        raise ValueError("该离线脚本仅支持单页材料清单；不得忽略后续材料")
    documents = overview["documents"]
    accepted = missing = 0
    for document in documents:
        lines = []
        for number in range(1, document["pages"] + 1):
            page = team.call("doc_clerk", "doc_read", doc=document["doc"], pages=str(number))
            if page.get("truncated"):
                raise ValueError("该离线脚本仅支持完整返回的数字页；不能把截断文本当作完整材料")
            lines.extend(page_lines(document, page["text"]))
        title = next(((ref, TITLES[line]) for ref, line in lines if line in TITLES), None)
        if title is None:
            raise ValueError("材料标题不属于本脚本已声明的 synthetic 标签；请扩展人工映射，不猜测分类")
        version = (
            "approved"
            if any(line == "版本：审批版" for _, line in lines)
            else ("signed" if any(line == "版本：签署版" for _, line in lines) else "na")
        )
        team.call(
            "doc_clerk", "doc_classify", doc=document["doc"], doc_type=title[1], version=version, evidence=[title[0]]
        )
        specs = team.call("doc_clerk", "field_spec", doc_type=title[1])["fields"]
        fields = [form(spec, lines) for spec in specs]
        if title[1] == "credit_approval":
            rejected = team.call(
                "doc_clerk",
                "fields_submit",
                doc=document["doc"],
                fields=[{"key": "credit_limit", "value": "999999999.00", "refs": [title[0]]}],
            )
            assert rejected["rejected"][0]["code"] == "E_UNGROUNDED"
        submitted = team.call("doc_clerk", "fields_submit", doc=document["doc"], fields=fields)
        if submitted["rejected"]:
            raise AssertionError(f"{document['doc']} grounded fixture rejected: {submitted['rejected']}")
        accepted += len(submitted["accepted"])
        missing += sum(item["value"] is None for item in fields)
        team.call("doc_clerk", "fields_get", doc=document["doc"])
        if title[1] in {"loan_contract", "guarantee_contract", "mortgage_contract", "trade_contract"}:
            team.call("doc_clerk", "seal_inspect", doc=document["doc"])
    team.call("completeness_reviewer", "doc_search", query="股东会决议")
    return {"documents": len(documents), "accepted_fields": accepted, "null_fields": missing}


def run_smoke(case_dir: Path, output: Path) -> dict:
    case_dir, output = case_dir.resolve(), output.resolve()
    if "test" in case_dir.parts or "dev" not in case_dir.parts:
        raise ValueError("该脚本只接受显式 dev 材料目录")
    if (output / "smoke.db").exists():
        raise ValueError("输出目录已有数据库；使用新目录以保证隔离")
    team = ScriptedTeam(case_dir, output)
    team.call("chief_reviewer", "case_open", path=str(case_dir))
    team.denied("doc_clerk", "checks_run", "E_ACTOR", check_ids=["C-DOC-001"])
    team.denied("payment_reviewer", "checks_run", "E_ACTOR", check_ids=["C-CON-001"])
    materials = record_materials(team)
    paragraphs = team.call("condition_analyst", "conditions_candidates")["paragraphs"]
    conditions = []
    for candidate in paragraphs:
        text = candidate["text"]
        is_resolution = bool(re.fullmatch(r"(?:放款前)?(?:须|需|应)?提供(?:股东会|董事会)决议", text))
        conditions.append(
            {
                "text": text,
                "refs": candidate["refs"],
                "confidence": 1.0 if is_resolution else 0.5,
                "category": "documents" if is_resolution else "pre_disbursement",
                "required_doc_types": ["board_resolution"] if is_resolution else [],
                "bound_check_id": "C-DOC-002" if is_resolution else None,
            }
        )
    team.call("condition_analyst", "conditions_submit", conditions=conditions)
    specs = team.call("condition_analyst", "checks_list")["checks"]
    for owner in ("condition_analyst", "completeness_reviewer", "contract_reviewer", "payment_reviewer"):
        owned = [spec for spec in specs if spec["owner"] == owner and spec["id"] != "C-APR-002"]
        deterministic = [spec["id"] for spec in owned if spec["kind"] == "deterministic"]
        if deterministic:
            team.call(owner, "checks_run", check_ids=deterministic)
        for spec in owned:
            if spec["kind"] != "deterministic":
                team.call(owner, "semantic_judge", check_id=spec["id"])
    team.call("condition_analyst", "semantic_judge", check_id="C-APR-002")
    initial = team.findings()
    assert len({finding["check_id"] for finding in initial}) == 20
    semantic = next(finding for finding in initial if finding["check_id"] == "C-USE-002")
    annotated = team.call(
        "payment_reviewer",
        "finding_annotate",
        finding_id=semantic["finding_id"],
        note="synthetic 离线协议验证：请审核员核对发票品名、交易标的与用途原文；未自行改判。",
    )
    team.call(
        "payment_reviewer",
        "finding_escalate",
        finding_id=annotated["finding_id"],
        question="synthetic 离线协议验证：三处原文均为同一采购标的，是否确认匹配？",
    )
    team.call("chief_reviewer", "policy_search", check_id="C-USE-002")
    team.call(
        "chief_reviewer", "report_draft", summary="synthetic 本地工具闭环，模型未运行；签章仅待人工，不证明真实有效。"
    )
    before = team.call("chief_reviewer", "case_overview")["pending_human"]
    pending = [finding for finding in team.findings() if finding["status"] == "needs_human"]
    target = next(finding for finding in pending if finding["check_id"] == "C-USE-002")
    args = {
        "finding_id": target["finding_id"],
        "action": "OVERRIDE_PASS",
        "comment": "synthetic 隔离测试审核员：按页面三处相同采购标的确认匹配；不评价真实交易。",
        "promote_to_policy": True,
    }
    count = team.decision_count()
    team.denied("chief_reviewer", "decision_record", "E_STATE", **args)
    assert team.decision_count() == count
    decision = team.call("chief_reviewer", "decision_record", approve=True, **args)
    policy = team.call("chief_reviewer", "policy_propose", decision_id=decision["decision_id"])
    team.denied("chief_reviewer", "policy_activate", "E_STATE", policy_id=policy["policy_id"])
    team.call("chief_reviewer", "policy_activate", approve=True, policy_id=policy["policy_id"])
    for finding in pending:
        if finding["finding_id"] == target["finding_id"]:
            continue
        team.call(
            "chief_reviewer",
            "decision_record",
            approve=True,
            finding_id=finding["finding_id"],
            action="REQUEST_DOCS",
            comment="synthetic 隔离测试审核员：未知项要求补充证据，不改判为通过。",
        )
    team.call("condition_analyst", "semantic_judge", check_id="C-APR-002")
    team.call("chief_reviewer", "report_draft", summary="synthetic 工具闭环已逐项模拟裁决；未知签章要求补充证据。")
    rendered = team.call("chief_reviewer", "report_render")
    team.denied("chief_reviewer", "report_finalize", "E_STATE")
    final = team.call("chief_reviewer", "report_finalize", approve=True)
    for key in ("markdown_path", "html_path"):
        assert Path(rendered[key]).is_file() and Path(rendered[key]).stat().st_size > 0
    seen = {row["tool"] for row in team.trace}
    assert seen == set(TOOL_INPUTS), set(TOOL_INPUTS) - seen
    result = {
        "profile": "scripted_roles_real_tools",
        "synthetic": True,
        "case_id": team.case_id,
        "run_id": team.run_id,
        "policy_id": policy["policy_id"],
        "model_calls": 0,
        "tools_exercised": len(seen),
        "roles": sorted({row["role"] for row in team.trace}),
        "materials": materials,
        "pending_before_scripted_officer": before,
        "scripted_decisions": team.decision_count(),
        "scripted_confirmations": team.approvals,
        "status": final["status"],
        "report": rendered,
        "limitations": [
            "脚本模拟角色与审核员，业务工具/数据库/报告真实执行；不是模型准确率评测。",
            "仅支持有明确标签的 dev 数字页；不读标准答案，不测试扫描识别质量。",
            "未知签章要求补证；未将人工测试批准宣称为真实业务审核或自动零人工。",
        ],
    }
    (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, default=REPO / "data/dev/dev-001")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    output = args.out or Path(tempfile.mkdtemp(prefix="loan-agent-smoke-"))
    print(json.dumps(run_smoke(args.case, output), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
