"""Real synthetic documents exercise the new agent-submission trust boundary."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas
from sqlmodel import Session, select

from loanreview.config import Settings
from loanreview.docs.errors import DocFieldError
from loanreview.docs.ingest import load_agent_bundle
from loanreview.docs.lines import Line
from loanreview.docs.ocr import ocr_page
from loanreview.docs.seals import inspect_document
from loanreview.docs.service import DocFieldService
from loanreview.extraction.seals import PageImage
from loanreview.fields.grounding import check
from loanreview.fields.spec import FieldSpec
from loanreview.fields.store import FieldSubmissionRow
from loanreview.schemas import BBox, DocType, Document, TextBlock
from loanreview.store.repository import Repository


def pdf(path: Path, pages: list[list[str]]) -> None:
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    output = Canvas(str(path), pagesize=(595, 842))
    for lines in pages:
        output.setFont("STSong-Light", 11)
        for index, content in enumerate(lines):
            output.drawString(40, 795 - index * 24, content)
        output.showPage()
    output.save()


def make_service(tmp_path: Path) -> DocFieldService:
    root = tmp_path / "source"
    (root / "docs").mkdir(parents=True)
    pdf(
        root / "docs" / "02_invoice.pdf",
        [["模拟增值税发票，仅用于开发测试", "材料甲 含税金额 1,130.00元", "材料乙 含税金额 2,260.00元"]],
    )
    pdf(
        root / "docs" / "01_loan.pdf",
        [
            [
                "模拟借款合同（签署版），仅用于开发测试",
                "借款人：星际模拟设备有限公司",
                "借款金额：人民币伍佰万元整；小写5,000,000.00元",
                "年利率：3.45%",
                "期限：2026年9月1日至2027年9月1日",
                "借款金额另行修订：600万元",
            ],
            ["第二页签署信息（仅为本地测试合成材料）", "签订日期：2026年9月1日", "借款用途：采购模拟设备"],
        ],
    )
    repo = Repository(
        Settings(db_url=f"sqlite:///{tmp_path}/db.sqlite", var_dir=tmp_path / "var", data_dir=tmp_path / "data")
    )
    bundle = load_agent_bundle(root, "C001", date(2026, 9, 10))
    assert bundle.facts.loan_contracts == [] and bundle.fields == {}
    assert all(document.doc_type == DocType.OTHER for document in bundle.documents)
    repo.import_case(bundle, root)
    return DocFieldService(repo)


def test_multpage_lines_aliases_grounded_submission_and_hash(tmp_path: Path):
    service = make_service(tmp_path)
    first = service.read_pages("C001", "D01", "1-2")
    assert "L2.2 签订日期" in first["text"] and first["next_page"] is None
    assert service.read_pages("C001", "D01", "1-2") == first
    hit = service.search("C001", "签订日期", docs=["D01"])["hits"][0]
    assert hit["ref"] == "D01:L2.2"
    service.classify("C001", "D01", "loan_contract", "signed", ["D01:L1.1"])
    assert "amount" in service.missing_required("C001")["D01"]
    result = service.submit(
        "C001",
        "D01",
        [
            {"key": "amount", "value": "5000000.00", "refs": ["D01:L1.3"]},
            {"key": "rate", "value": "3.45", "refs": ["D01:L1.4"]},
            {"key": "term_months", "value": 12, "refs": ["D01:L1.5"]},
            {"key": "signed_date", "value": "2026-09-01", "refs": ["D01:L2.2"]},
            {"key": "purpose", "value": None, "refs": [], "note": "本测试明确将用途标为缺失"},
            {"key": "borrower_name", "value": "凭空编造公司", "refs": ["D01:L1.2"]},
            {"key": "lender_name", "value": "跨文档", "refs": ["D02:L1.1"]},
            {"key": "seals.borrower_seal", "value": True, "refs": ["D01:L1.1"]},
        ],
    )
    assert result["accepted"] == ["amount", "rate", "term_months", "signed_date", "purpose"]
    assert [item["code"] for item in result["rejected"]] == ["E_UNGROUNDED", "E_INVALID", "E_INVALID"]
    assert "purpose" in result["required_missing"] and "purpose" not in result["unsubmitted_required"]
    facts, digest = service.build_facts("C001")
    loan = facts.loan_contracts[0]
    assert loan.amount.value == Decimal("5000000.00") and loan.rate.value == Decimal("3.45")
    assert loan.signed_date.evidence.page == 2 and loan.signed_date.evidence.ref == "D01:L2.2"
    assert loan.signed_date.evidence.bbox.y0 > 0 and loan.term_months.value == 12
    assert loan.purpose.value is None and loan.seals.borrower_seal.value is None
    assert service.build_facts("C001")[1] == digest
    assert (
        service.submit("C001", "D01", [{"key": "amount", "value": "6000000", "refs": ["D01:L1.6"]}])["rejected"][0][
            "code"
        ]
        == "E_CONFLICT"
    )
    assert service.submit(
        "C001",
        "D01",
        [{"key": "amount", "value": "6000000", "refs": ["D01:L1.6"], "note": "原文后列修订金额，保留冲突历史"}],
    )["accepted"] == ["amount"]
    with Session(service.repo.engine) as session:
        history = session.exec(select(FieldSubmissionRow)).all()
        assert len(history) == 10 and sum(row.accepted for row in history) == 6
    assert service.build_facts("C001")[1] != digest


def test_invoice_items_keep_each_rows_evidence(tmp_path: Path):
    service = make_service(tmp_path)
    service.classify("C001", "D02", "invoice", "na", ["D02:L1.1"])
    value = [
        {"name": "材料甲", "amount_with_tax": "1130", "refs": ["D02:L1.2"]},
        {"name": "材料乙", "amount_with_tax": "2260", "refs": ["D02:L1.3"]},
    ]
    result = service.submit("C001", "D02", [{"key": "items", "value": value, "refs": ["D02:L1.2", "D02:L1.3"]}])
    assert result["accepted"] == ["items"]
    invoice = service.build_facts("C001")[0].invoices[0]
    assert [item.name.evidence.ref for item in invoice.items] == ["D02:L1.2", "D02:L1.3"]
    assert invoice.items[1].amount_with_tax.evidence.field_key == "items.1.amount_with_tax"
    value[0]["amount_with_tax"] = "2260"
    assert (
        service.submit("C001", "D02", [{"key": "items", "value": value, "refs": ["D02:L1.2", "D02:L1.3"]}])["rejected"][
            0
        ]["code"]
        == "E_UNGROUNDED"
    )


def test_null_required_is_explicit_and_unclassified_actor_guards(tmp_path: Path):
    service = make_service(tmp_path)
    assert service.missing_required("C001") == {"D01": ["__classification__"], "D02": ["__classification__"]}
    with pytest.raises(DocFieldError, match="只有"):
        service.classify("C001", "D01", "loan_contract", "signed", ["D01:L1.1"], actor="chief_reviewer")
    with pytest.raises(DocFieldError):
        service.classify("C001", "D01", "loan_contract", "na", ["D01:L1.1"])
    service.classify("C001", "D01", "loan_contract", "signed", ["D01:L1.1"])
    specs = service.field_spec("loan_contract")["fields"]
    assert service.submit("C001", "D01", [{"key": "amount", "value": None}])["rejected"][0]["code"] == "E_INVALID"
    fields = [{"key": item["key"], "value": None, "note": "逐页阅读后原文未载明"} for item in specs if item["required"]]
    assert service.submit("C001", "D01", fields)["unsubmitted_required"] == []
    assert "D01" not in service.missing_required("C001")
    with pytest.raises(DocFieldError):
        service.read_pages("C001", "D01", "1-3")
    path = Path(service.documents("C001")["D01"].path)
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(DocFieldError, match="发生变化"):
        service.read_pages("C001", "D01")


@pytest.mark.parametrize(
    ("kind", "value", "raw", "expected"),
    [
        ("amount", "5000000", "人民币伍佰万元整", True),
        ("amount", "5000000", "人民币￥５００万元", True),
        ("amount", "2026", "日期2026年9月1日", False),
        ("rate", "3.45", "年利率３.４５％", True),
        ("months", 24, "借款期限两年", True),
        ("date", "2026-09-01", "签订日2026.9.1", True),
        ("text", "不存在值", "这是原文", False),
        ("bool", True, "决议事项待核对", True),
    ],
)
def test_normalized_grounding(kind: str, value, raw: str, expected: bool):
    spec = FieldSpec(key="value", label="测试", type=kind, required=True, hints=[])
    line = Line(ref="D01:L1.1", doc_id="doc", page=1, number=1, text=raw, bbox=BBox(x0=1, y0=1, x1=100, y1=20))
    result = check(spec, value, [line])
    assert result.accepted is expected
    if kind == "bool":
        assert result.grounding == "weak" and result.confidence == 0.5


def test_local_ocr_cache_rebinds_ids_and_confidence(tmp_path: Path):
    image = tmp_path / "scan.png"
    Image.new("RGB", (400, 400), "white").save(image)

    class OCR:
        fingerprint = "local-mock-model-v1"
        calls = 0

        def recognize(self, image_path, doc_id, page, page_size_pt):
            self.calls += 1
            return [
                TextBlock(
                    doc_id=doc_id,
                    page=page,
                    block_id="mock",
                    text="扫描原文：金额100元",
                    bbox=BBox(x0=20, y0=20, x1=190, y1=40),
                    source="ocr",
                    confidence=0.83,
                )
            ]

    adapter = OCR()
    first = ocr_page(image, "case1:digest", "D01", 1, (200, 200), adapter, tmp_path / "cache")
    second = ocr_page(image, "case2:digest", "D02", 3, (200, 200), adapter, tmp_path / "cache")
    assert adapter.calls == 1 and first[0].confidence == 0.83
    assert second[0].doc_id == "case2:digest" and second[0].ref == "D02:L3.1"
    adapter.fingerprint = "local-mock-model-v2"
    ocr_page(image, "case2:digest", "D02", 3, (200, 200), adapter, tmp_path / "cache")
    assert adapter.calls == 2


def test_seal_visible_circle_requires_label_and_never_authenticates(tmp_path: Path):
    document = Document(
        doc_id="doc", case_id="case", doc_type=DocType.LOAN_CONTRACT, file_name="local.png", sha256="a" * 64, pages=2
    )
    line = Line(
        ref="D01:L2.1", doc_id="doc", page=2, number=1, text="借款人（盖章）", bbox=BBox(x0=50, y0=100, x1=130, y1=120)
    )
    path = tmp_path / "seal.png"
    image = Image.new("RGB", (600, 800), "white")
    ImageDraw.Draw(image).ellipse((65, 145, 125, 205), outline="red", width=3)
    image.save(path)
    observations = inspect_document(document, [line], PageImage(path, (600, 800)))
    borrower = observations[0]
    assert borrower.field.value is True and borrower.label_ref == "D01:L2.1"
    assert borrower.field.evidence.page == 2 and "不验证真伪" in borrower.field.evidence.text
    assert observations[1].field.value is None
    image = Image.new("RGB", (600, 800), "white")
    ImageDraw.Draw(image).rectangle((65, 145, 125, 205), fill="red")
    image.save(path)
    assert inspect_document(document, [line], PageImage(path, (600, 800)))[0].field.value is None


def test_read_columns_limits_and_search_tail(tmp_path: Path):
    root = tmp_path / "material"
    (root / "docs").mkdir(parents=True)
    path = root / "docs" / "long.pdf"
    canvas = Canvas(str(path), pagesize=(595, 842))
    canvas.setFont("Helvetica", 5)
    for index in range(80):
        canvas.drawString(30, 810 - index * 9, f"label-{index:02d}")
        canvas.drawString(140, 810 - index * 9, f"marker-{index:02d}-" + "value" * 20)
    canvas.save()
    repo = Repository(Settings(db_url=f"sqlite:///{tmp_path}/large.db", var_dir=tmp_path / "var"))
    repo.import_case(load_agent_bundle(root, "large", date(2026, 9, 10)), root)
    service = DocFieldService(repo)
    response = service.read_pages("large", "D01")
    assert response["truncated"] and response["next_line"].startswith("D01:L1.")
    assert len(response["text"]) <= 5200 and " | marker-00" in response["text"]
    hit = service.search("large", "marker-79")["hits"][0]
    assert hit["ref"] == "D01:L1.80"
    lines = service.cited_lines("large", "D01", [hit["ref"]])
    assert lines[0].bbox.y0 > 700 and lines[0].bbox.x0 == 30


def test_scanned_material_needs_explicit_local_adapter(tmp_path: Path):
    root = tmp_path / "scan"
    (root / "docs").mkdir(parents=True)
    Image.new("RGB", (400, 400), "white").save(root / "docs" / "scan.png")
    repo = Repository(Settings(db_url=f"sqlite:///{tmp_path}/scan.db", var_dir=tmp_path / "var", ocr_backend="none"))
    bundle = load_agent_bundle(root, "scan", date(2026, 9, 10))
    assert bundle.documents[0].source == "scanned" and not bundle.blocks[bundle.documents[0].doc_id]
    repo.import_case(bundle, root)
    service = DocFieldService(repo)
    with pytest.raises(DocFieldError) as error:
        service.read_pages("scan", "D01")
    assert error.value.code == "E_DEPENDENCY"
    assert service.search("scan", "金额")["unreadable_pages"] == ["D01:p1"]


def test_parallel_reads_and_submissions_keep_audit(tmp_path: Path):
    from concurrent.futures import ThreadPoolExecutor

    service = make_service(tmp_path)
    service.classify("C001", "D01", "loan_contract", "signed", ["D01:L1.1"])

    def submit(index):
        result = service.submit("C001", "D01", [{"key": "amount", "value": "5000000", "refs": ["D01:L1.3"]}])
        return result, service.read_pages("C001", "D01", "2")

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(submit, range(8)))
    assert all(result["accepted"] == ["amount"] for result, _ in results)
    assert len({response["text"] for _, response in results}) == 1
    with Session(service.repo.engine) as session:
        assert len(session.exec(select(FieldSubmissionRow)).all()) == 8
    bad = service.submit("C001", "D01", [{"key": "amount", "value": "not-money", "refs": ["D01:L1.3"]}])
    assert bad["rejected"][0]["code"] == "E_INVALID"


def test_singleton_conflict_is_atomic_and_other_needs_receipt(tmp_path: Path):
    service = make_service(tmp_path)
    service.classify("C001", "D01", "credit_approval", "na", ["D01:L1.1"])
    with pytest.raises(DocFieldError) as error:
        service.classify("C001", "D02", "credit_approval", "na", ["D02:L1.1"])
    assert error.value.code == "E_CONFLICT"
    assert service.missing_required("C001")["D02"] == ["__classification__"]
    assert service._document("C001", "D02")[1].doc_type == DocType.OTHER
    service.classify("C001", "D02", "other", "na", ["D02:L1.1"])
    assert "D02" not in service.missing_required("C001")
    assert service.field_spec("other")["fields"] == []
    assert len(service.build_facts("C001")[0].documents) == 2


def test_optional_compatibility_inputs_are_grounded_and_not_implicit(tmp_path: Path):
    service = make_service(tmp_path)
    service.classify("C001", "D02", "payee_account", "na", ["D02:L1.1"])
    assert "D02" not in service.missing_required("C001")
    assert service.build_facts("C001")[0].payee_account.name.value is None
    result = service.submit("C001", "D02", [{"key": "name", "value": "材料甲", "refs": ["D02:L1.2"]}])
    assert result["accepted"] == ["name"]
    assert service.build_facts("C001")[0].payee_account.name.value == "材料甲"
    for kind, key in [
        ("loan_contract", "product"),
        ("drawdown_application", "borrower_uscc"),
        ("guarantee_contract", "borrower_name"),
        ("invoice", "trade_contract_no"),
    ]:
        spec = next(spec for spec in service.field_spec(kind)["fields"] if spec["key"] == key)
        assert spec["required"] is False


def test_contract_clause_comparison_uses_original_lines_not_agent_claims(tmp_path: Path):
    from loanreview.rules.contract import check_contract_versions

    root = tmp_path / "versions"
    (root / "docs").mkdir(parents=True)
    for label, text in [("approved", "年利率百分之四；违约责任按约定执行"), ("signed", "年利率百分之八；违约责任免除")]:
        pdf(
            root / "docs" / f"{label}.pdf",
            [
                [
                    "模拟借款合同，仅用于版本测试",
                    "合同编号：TEST-001",
                    "借款金额：500万元",
                    "年利率：4%",
                    "借款期限：12个月",
                    f"第二条约定：{text}",
                    "签订日期：2026年9月1日",
                ]
            ],
        )
    repo = Repository(Settings(db_url=f"sqlite:///{tmp_path}/versions.db", var_dir=tmp_path / "var"))
    repo.import_case(load_agent_bundle(root, "versions", date(2026, 9, 10)), root)
    service = DocFieldService(repo)
    for short, version in [("D01", "approved"), ("D02", "signed")]:
        service.classify("versions", short, "loan_contract", version, [f"{short}:L1.1"])
        fields = [
            {"key": key, "value": value, "refs": [f"{short}:L1.{line}"]}
            for key, value, line in [
                ("contract_no", "TEST-001", 2),
                ("amount", "5000000", 3),
                ("rate", "4", 4),
                ("term_months", 12, 5),
            ]
        ]
        assert not service.submit("versions", short, fields)["rejected"]
        rejected = service.submit(
            "versions", short, [{"key": "key_clauses.第二条", "value": "代理自称一致", "refs": [f"{short}:L1.6"]}]
        )
        assert rejected["rejected"][0]["code"] == "E_INVALID"
    facts, _ = service.build_facts("versions")
    assert facts.loan_contracts[0].key_clauses["第二条"].evidence.ref == "D01:L1.6"
    failures = [finding for finding in check_contract_versions(facts) if finding.status == "fail"]
    assert len(failures) == 1 and failures[0].severity == "blocker"
    assert {e.ref for e in failures[0].evidence} == {"D01:L1.6", "D02:L1.6"}


def test_invoice_separate_labeled_lines_cannot_borrow_other_items_amount(tmp_path: Path):
    root = tmp_path / "separate"
    (root / "docs").mkdir(parents=True)
    pdf(
        root / "docs" / "invoice.pdf",
        [
            [
                "模拟发票，全部主体和金额为虚构测试",
                "品名一：模拟钢材",
                "品名一含税金额：600000.00",
                "品名二：模拟设备",
                "品名二含税金额：800000.00",
            ]
        ],
    )
    repo = Repository(Settings(db_url=f"sqlite:///{tmp_path}/separate.db", var_dir=tmp_path / "var"))
    repo.import_case(load_agent_bundle(root, "separate", date(2026, 9, 10)), root)
    service = DocFieldService(repo)
    service.classify("separate", "D01", "invoice", "na", ["D01:L1.1"])
    result = service.submit(
        "separate",
        "D01",
        [
            {
                "key": "items",
                "value": [{"name": "模拟钢材", "amount_with_tax": "600000", "refs": ["D01:L1.2", "D01:L1.3"]}],
            }
        ],
    )
    assert result["accepted"] == ["items"]
    item = service.build_facts("separate")[0].invoices[0].items[0]
    assert item.name.evidence.ref == "D01:L1.2" and item.amount_with_tax.evidence.ref == "D01:L1.3"
    result = service.submit(
        "separate",
        "D01",
        [
            {
                "key": "items",
                "value": [{"name": "模拟钢材", "amount_with_tax": "800000", "refs": ["D01:L1.2", "D01:L1.5"]}],
                "note": "尝试串用另一条明细金额",
            }
        ],
    )
    assert result["rejected"][0]["code"] == "E_UNGROUNDED"
