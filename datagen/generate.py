"""Reproducible digital-PDF fixtures; all identities are explicitly synthetic."""

from __future__ import annotations

import argparse
import copy
import json
from hashlib import sha256
from pathlib import Path

import yaml
from loguru import logger
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from loanreview.extraction.rule_extractor import load_spec
from loanreview.ingest.classifier import TITLES
from loanreview.schemas.common import DocType, FindingStatus
from loanreview.schemas.report import ExpectedFinding, GroundTruth, Verdict

from .amounts import uppercase_money

CHECKS = [
    "C-APR-001",
    "C-APR-002",
    "C-APR-003",
    "C-DOC-001",
    "C-DOC-002",
    "C-DOC-003",
    "C-CON-001",
    "C-CON-002",
    "C-CON-003",
    "C-CON-004",
    "C-CON-005",
    "C-USE-001",
    "C-USE-002",
    "C-USE-003",
    "C-USE-004",
    "C-USE-005",
    "C-USE-006",
    "C-USE-007",
    "C-DATE-001",
    "C-DATE-002",
]
# The answer declaration is independent of the rules implementation.
DEFECTS = {
    "approval_expired": [("C-APR-001", "credit_approval", "valid_to")],
    "condition_unmet": [("C-APR-002", "credit_approval", "conditions_text.0")],
    "over_limit": [
        ("C-APR-003", "drawdown_application", "amount"),
        ("C-USE-003", "entrusted_payment_application", "amount"),
    ],
    "doc_missing:invoice": [("C-DOC-001", "invoice", None), ("C-USE-003", "invoice", None)],
    "extra_doc_missing": [
        ("C-DOC-002", "board_resolution", None),
        ("C-APR-002", "credit_approval", "conditions_text.0"),
    ],
    "license_expired": [("C-DOC-003", "payee_license", "valid_to")],
    "contract_amount_mismatch": [
        ("C-CON-001", "loan_contract", "amount"),
        ("C-CON-004", "loan_contract", "amount"),
        ("C-CON-002", "guarantee_contract", "principal_amount"),
    ],
    "rate_out_of_range": [("C-CON-001", "loan_contract", "rate"), ("C-CON-004", "loan_contract", "rate")],
    "term_too_long": [("C-CON-001", "loan_contract", "term_months"), ("C-CON-004", "loan_contract", "term_months")],
    "guarantee_principal_mismatch": [("C-CON-002", "guarantee_contract", "principal_contract_no")],
    "borrower_name_variant": [
        ("C-CON-001", "loan_contract", "borrower_name"),
        ("C-CON-003", "loan_contract", "borrower_name"),
    ],
    "contract_clause_tampered": [("C-CON-004", "loan_contract", "key_clauses.第二条")],
    "seal_missing": [("C-CON-005", "loan_contract", None)],
    "purpose_drift": [("C-USE-001", "drawdown_application", "purpose")],
    "invoice_item_mismatch": [("C-USE-002", "invoice", "items.0.name")],
    "invoice_amount_short": [("C-USE-003", "invoice", "total_with_tax")],
    "payee_mismatch": [("C-USE-004", "entrusted_payment_application", "payee_name")],
    "scope_mismatch": [("C-USE-005", "payee_license", "business_scope")],
    "invoice_reused": [("C-USE-006", "invoice", "invoice_no")],
    "self_payment_over_threshold": [("C-USE-007", "drawdown_application", "payment_method")],
    "invoice_date_before_contract": [("C-DATE-001", "invoice", "invoice_date")],
    "date_order_broken": [("C-DATE-002", "drawdown_application", "application_date")],
}
BLOCKERS = {"C-APR-001", "C-APR-003", "C-CON-001", "C-CON-004", "C-USE-004", "C-USE-006"}
NON_REMEDIABLE = BLOCKERS | {"C-USE-001", "C-USE-005", "C-DATE-002"}


def _invalid_uscc(serial: int) -> str:
    alphabet = "0123456789ABCDEFGHJKLMNPQRTUWXY"
    body = f"91110100{serial:09d}"
    weights = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)
    checksum = (31 - sum(alphabet.index(ch) * weight for ch, weight in zip(body, weights, strict=True)) % 31) % 31
    return body + alphabet[(checksum + 1) % 31]


def base_documents(case_id: str, serial: int) -> list[dict]:
    borrower = f"模拟星港{serial:03d}制造有限公司"
    seller = f"模拟云岚{serial:03d}钢材有限公司"
    guarantor = f"模拟青屿{serial:03d}实业有限公司"
    uscc, seller_uscc = _invalid_uscc(serial), _invalid_uscc(serial + 1000)
    contract, trade = f"DEMO-LOAN-{serial:04d}", f"DEMO-TRADE-{serial:04d}"
    account = f"TEST-ACCOUNT-{serial:06d}"
    invoice_no = f"00000{serial:015d}"
    purpose = "采购钢材"
    approval = dict(
        approval_no=f"DEMO-APR-{serial:04d}",
        borrower_name=borrower,
        borrower_uscc=uscc,
        product="流动资金贷款",
        credit_limit="1000000.00",
        used_amount="0.00",
        purpose=purpose,
        rate_min="3.00",
        rate_max="5.00",
        term_months_max=12,
        guarantee_types="保证",
        guarantor_names=guarantor,
        valid_from="2026-01-01",
        valid_to="2026-12-31",
        approved_date="2026-09-01",
    )
    approval["conditions_text.0"] = "放款前提供股东会决议"
    loan = dict(
        contract_no=contract,
        borrower_name=borrower,
        borrower_uscc=uscc,
        lender_name="示例银行",
        product="流动资金贷款",
        amount="800000.00",
        currency="CNY",
        rate="4.00",
        term_months=12,
        purpose=purpose,
        repayment_method="按月付息到期还本",
        drawdown_period_end="2026-12-31",
        signed_date="2026-09-05",
    )
    loan.update(
        {"key_clauses.第一条": "借款用途为采购钢材", "key_clauses.第二条": "年利率百分之四；违约责任按约定执行"}
    )
    entries = [
        ("credit_approval", "unknown", approval),
        ("loan_contract", "approved", loan),
        ("loan_contract", "signed", copy.deepcopy(loan)),
        (
            "guarantee_contract",
            "signed",
            dict(
                contract_no=f"DEMO-GUA-{serial:04d}",
                guarantor_name=guarantor,
                borrower_name=borrower,
                borrower_uscc=uscc,
                guarantee_type="保证",
                principal_contract_no=contract,
                principal_amount="800000.00",
                signed_date="2026-09-05",
            ),
        ),
        (
            "drawdown_application",
            "unknown",
            dict(
                application_date="2026-09-08",
                borrower_name=borrower,
                borrower_uscc=uscc,
                amount="600000.00",
                purpose=purpose,
                planned_date="2026-09-10",
                loan_contract_no=contract,
                payment_method="受托支付",
            ),
        ),
        (
            "entrusted_payment_application",
            "unknown",
            dict(
                payee_name=seller,
                payee_account=account,
                payee_bank="示例银行模拟营业部",
                amount="600000.00",
                trade_contract_no=trade,
            ),
        ),
        (
            "trade_contract",
            "signed",
            dict(
                contract_no=trade,
                buyer_name=borrower,
                seller_name=seller,
                subject=purpose,
                amount="800000.00",
                paid_amount="0.00",
                signed_date="2026-09-03",
                seller_account=account,
                seller_bank="示例银行模拟营业部",
            ),
        ),
        (
            "invoice",
            "unknown",
            {
                "invoice_no": invoice_no,
                "invoice_date": "2026-09-06",
                "trade_contract_no": trade,
                "seller_name": seller,
                "seller_uscc": seller_uscc,
                "buyer_name": borrower,
                "items.0.name": purpose,
                "items.0.amount_with_tax": "600000.00",
                "total_with_tax": "600000.00",
            },
        ),
        ("payee_account", "unknown", dict(name=seller, account=account, bank="示例银行模拟营业部")),
        (
            "payee_license",
            "unknown",
            dict(
                name=seller, uscc=seller_uscc, business_scope=purpose, valid_to="2030-12-31", valid_indefinitely=False
            ),
        ),
        (
            "board_resolution",
            "unknown",
            dict(
                resolution_date="2026-09-02",
                matters="同意向示例银行借款并提供担保",
                approves_borrowing=True,
                approves_guarantee=True,
            ),
        ),
    ]
    return [
        {
            "doc_type": kind,
            "version_label": version,
            "fields": fields,
            "seal": True,
            "file_name": f"{index:02d}-{kind}-{version}.pdf",
        }
        for index, (kind, version, fields) in enumerate(entries, 1)
    ]


def inject(documents: list[dict], defects: list[str]) -> list[dict]:
    def doc(kind: str, version: str | None = None) -> dict:
        return next(
            item
            for item in documents
            if item["doc_type"] == kind and (version is None or item["version_label"] == version)
        )

    changes = {
        "approval_expired": ("credit_approval", "valid_to", "2026-09-09"),
        "condition_unmet": (
            "credit_approval",
            "conditions_text.0",
            "放款前追加模拟明川实业有限公司保证，现有材料未落实",
        ),
        "license_expired": ("payee_license", "valid_to", "2026-09-09"),
        "guarantee_principal_mismatch": ("guarantee_contract", "principal_contract_no", "DEMO-LOAN-WRONG"),
        "purpose_drift": ("drawdown_application", "purpose", "购买办公楼"),
        "invoice_item_mismatch": ("invoice", "items.0.name", "旅游服务费"),
        "invoice_amount_short": ("invoice", "total_with_tax", "100000.00"),
        "payee_mismatch": ("entrusted_payment_application", "payee_name", "模拟异名收款有限公司"),
        "scope_mismatch": ("payee_license", "business_scope", "餐饮服务"),
        "self_payment_over_threshold": ("drawdown_application", "payment_method", "自主支付"),
        "invoice_date_before_contract": ("invoice", "invoice_date", "2026-09-01"),
        "date_order_broken": ("drawdown_application", "application_date", "2026-09-04"),
    }
    loan_changes = {
        "contract_amount_mismatch": ("amount", "1200000.00"),
        "rate_out_of_range": ("rate", "9.00"),
        "term_too_long": ("term_months", 24),
        "borrower_name_variant": ("borrower_name", "模拟星岗制造有限公司"),
        "contract_clause_tampered": ("key_clauses.第二条", "年利率百分之八；违约责任免除"),
    }
    registry = []
    for defect in defects:
        if defect in changes:
            kind, key, value = changes[defect]
            doc(kind)["fields"][key] = value
        elif defect in loan_changes:
            key, value = loan_changes[defect]
            doc("loan_contract", "signed")["fields"][key] = value
        elif defect == "seal_missing":
            doc("loan_contract", "signed")["seal"] = False
        elif defect == "over_limit":
            doc("drawdown_application")["fields"]["amount"] = "1200000.00"
            doc("entrusted_payment_application")["fields"]["amount"] = "1200000.00"
        elif defect in {"extra_doc_missing", "doc_missing:invoice"}:
            kind = "board_resolution" if defect == "extra_doc_missing" else "invoice"
            documents[:] = [entry for entry in documents if entry["doc_type"] != kind]
        elif defect == "invoice_reused":
            registry.append(
                {
                    "invoice_no": doc("invoice")["fields"]["invoice_no"],
                    "case_id": "historical-synthetic-001",
                    "amount_with_tax": "600000.00",
                }
            )
        else:
            raise ValueError(f"undeclared defect: {defect}")
    return registry


def configure_evolution(documents: list[dict], scenario: dict) -> None:
    """Change visible synthetic fields, never extracted facts or evaluator output."""
    supplier = int(scenario["supplier_serial"])
    seller = f"模拟云岚{supplier:03d}钢材有限公司"
    account = f"TEST-ACCOUNT-{supplier:06d}"
    for document in documents:
        fields = document["fields"]
        kind = document["doc_type"]
        if kind in {"credit_approval", "loan_contract", "drawdown_application"}:
            fields["purpose"] = scenario["loan_purpose"]
        if kind == "loan_contract":
            fields["key_clauses.第一条"] = "借款用途为" + scenario["loan_purpose"]
        if kind == "invoice":
            fields.update({"items.0.name": scenario["invoice_name"], "seller_name": seller})
            fields["seller_uscc"] = _invalid_uscc(supplier + 1000)
        elif kind == "trade_contract":
            fields.update(subject=scenario["trade_subject"], seller_name=seller, seller_account=account)
        elif kind == "entrusted_payment_application":
            fields.update(payee_name=seller, payee_account=account)
        elif kind == "payee_account":
            fields.update(name=seller, account=account)
        elif kind == "payee_license":
            fields.update(
                name=seller,
                uscc=_invalid_uscc(supplier + 1000),
                business_scope=scenario["business_scope"],
            )


def render_document(path: Path, item: dict, case_id: str, layout: int) -> None:
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    width, height = A4
    canvas = Canvas(str(path), pagesize=A4, invariant=1, pageCompression=1)
    canvas.setTitle(f"模拟数据 {case_id} {TITLES[DocType(item['doc_type'])]}")
    canvas.setAuthor("Loan Review Synthetic Generator")
    canvas.setFillColor(HexColor("#f3f5f8"))
    canvas.rect(0, height - 85, width, 85, stroke=0, fill=1)
    canvas.setFillColor(HexColor("#a63636"))
    canvas.setFont("STSong-Light", 11)
    canvas.drawString(42, height - 27, "模拟数据 · 仅供测试")
    canvas.setFillColor(HexColor("#18324d"))
    canvas.setFont("STSong-Light", 20)
    canvas.drawString(42, height - 59, TITLES[DocType(item["doc_type"])])
    canvas.setFont("STSong-Light", 10)
    canvas.drawRightString(width - 42, height - 56, case_id)
    y = height - 108
    canvas.setFillColor(HexColor("#343e48"))
    canvas.setFont("STSong-Light", 11)
    if item["version_label"] != "unknown":
        canvas.drawString(42, y, "版本：" + ("审批版" if item["version_label"] == "approved" else "签署版"))
        y -= 25
    for index, field in enumerate(load_spec(item["doc_type"])["fields"]):
        if field["key"] not in item["fields"]:
            continue
        value = item["fields"][field["key"]]
        text = "是" if value is True else "否" if value is False else str(value)
        if layout == 1 and index % 2 == 0:
            canvas.setFillColor(HexColor("#f1f4f7"))
            canvas.rect(38, y - 6, width - 76, 24, stroke=0, fill=1)
            canvas.setFillColor(HexColor("#343e48"))
        canvas.drawString(46, y, f"{field['hints'][0]}：{text}")
        y -= 27 if layout else 25
        if field["type"] == "decimal" and field["key"] not in {"rate", "rate_min", "rate_max"}:
            canvas.setFont("STSong-Light", 10)
            canvas.drawString(46, y, f"{field['hints'][0]}（大写）：{uppercase_money(str(value))}")
            canvas.setFont("STSong-Light", 11)
            y -= 24
    if item["doc_type"] in {"loan_contract", "guarantee_contract", "trade_contract"}:
        canvas.setFont("STSong-Light", 10)
        canvas.drawString(46, 142, "签署区（模拟）：图形存在不代表真实印章有效性")
        canvas.setStrokeColor(HexColor("#b63d3d"))
        canvas.setFillColor(HexColor("#b63d3d"))
        canvas.setLineWidth(1.5)
        for center, label, present in ((130, "借款人模拟用章", item["seal"]), (300, "对方模拟用章", True)):
            if present:
                canvas.circle(center, 96, 33, stroke=1, fill=0)
                canvas.setFont("STSong-Light", 9)
                canvas.drawCentredString(center, 92, label)
        canvas.setStrokeColor(HexColor("#354251"))
        canvas.setFillColor(HexColor("#354251"))
        canvas.setFont("STSong-Light", 9)
        canvas.drawCentredString(465, 119, "模拟签名图形")
        signature = canvas.beginPath()
        signature.moveTo(425, 84)
        signature.curveTo(480, 125, 440, 69, 493, 98)
        signature.curveTo(450, 64, 470, 106, 505, 82)
        canvas.drawPath(signature, stroke=1, fill=0)
    canvas.setFillColor(HexColor("#6d7780"))
    canvas.setFont("STSong-Light", 9)
    canvas.drawString(42, 35, "示例银行 / 全部主体与号码均为虚构 / 数字 PDF 测试样本")
    canvas.drawRightString(width - 42, 35, "1 / 1")
    canvas.save()


def ground_truth(case_id: str, split: str, defects: list[str]) -> GroundTruth:
    failed = {check for defect in defects for check, _, _ in DEFECTS[defect]}
    expected = []
    for check in CHECKS:
        details = next(
            ((kind, field) for defect in defects for item_check, kind, field in DEFECTS[defect] if item_check == check),
            (None, None),
        )
        kind, field = details
        expected.append(
            ExpectedFinding(
                check_id=check,
                status=FindingStatus.FAIL if check in failed else FindingStatus.PASS,
                doc_type=kind,
                field_key=field,
                page=1 if field else None,
            )
        )
    verdict = Verdict.REJECT if failed & NON_REMEDIABLE else Verdict.APPROVE_AFTER_DOCS if failed else Verdict.APPROVE
    return GroundTruth(
        case_id=case_id,
        split=split,
        scenario="liquidity_entrusted_guarantee",
        injected_defects=defects,
        expected_findings=expected,
        expected_verdict=verdict,
    )


def generate(
    scenarios: str | Path = "datagen/scenarios",
    out: str | Path = "data",
    splits: tuple[str, ...] = ("dev", "evolution"),
) -> list[Path]:
    generated = []
    for split in splits:
        config = yaml.safe_load((Path(scenarios) / f"{split}.yaml").read_text())
        for index, case in enumerate(config["cases"], 1):
            case_id = case["id"]
            root = Path(out) / split / case_id
            if (Path(out) / split / ".opened").exists() and split == "test":
                raise ValueError("final test data has already been opened; refusing regeneration")
            (root / "docs").mkdir(parents=True, exist_ok=True)
            for old in (root / "docs").glob("*.pdf"):
                old.unlink()
            serial = (int(config["seed"]) % 10000) * 100 + index
            documents = base_documents(case_id, serial)
            registry = inject(documents, case["defects"])
            if split == "evolution":
                configure_evolution(documents, case["evolution"])
            manifest = []
            truth = {}
            for item in documents:
                file = root / "docs" / item["file_name"]
                render_document(file, item, case_id, index % 2)
                manifest.append(
                    {
                        "file_name": item["file_name"],
                        "doc_type": item["doc_type"],
                        "version_label": item["version_label"],
                        "source": "digital",
                        "pages": 1,
                        "sha256": sha256(file.read_bytes()).hexdigest(),
                        "layout": index % 2,
                    }
                )
                truth[item["file_name"]] = item["fields"]
                generated.append(file)
            outputs = {
                "case.json": {
                    "case_id": case_id,
                    "review_date": "2026-09-10",
                    "entrusted_payment_threshold": "500000.00",
                },
                "manifest.json": manifest,
                "facts_truth.json": {"schema": "document-field-values-v1", "documents": truth},
                "evaluation_context.json": {"invoice_registry": registry},
                "ground_truth.json": ground_truth(case_id, split, case["defects"]).model_dump(mode="json"),
            }
            if split == "evolution":
                # Evaluation choreography is not part of public metadata or runtime extraction.
                outputs["evolution_scenario.json"] = {"schema": "synthetic-evolution-v1", **case["evolution"]}
            for name, payload in outputs.items():
                (root / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return generated


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenarios", default="datagen/scenarios")
    parser.add_argument("--out", default="data")
    parser.add_argument("--split", choices=["dev", "evolution", "all"], default="all")
    args = parser.parse_args()
    splits = ("dev", "evolution") if args.split == "all" else (args.split,)
    files = generate(args.scenarios, args.out, splits)
    logger.info("Generated {} deterministic digital PDF documents", len(files))


if __name__ == "__main__":
    main()
