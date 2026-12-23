import json
from pathlib import Path

import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas
from sqlmodel import Session, select

from loanreview.config import Settings
from loanreview.docs.errors import DocFieldError
from loanreview.docs.service import DocFieldService
from loanreview.fields.store import ClassificationRow
from loanreview.store.agent_store import open_agent_case
from loanreview.store.repository import Repository


def materials(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    canvas = Canvas(str(source / "01.pdf"), invariant=1)
    for lines in (
        ["模拟主体借款合同", "合同编号：SYNTHETIC-LOAN-1"],
        ["模拟董事会决议附件", "决议日期：2026-09-01"],
        ["模拟董事会决议续页", "决议事项：同意向示例银行借款"],
        ["模拟收款人账户信息", "户名：模拟月岬材料有限公司"],
    ):
        canvas.setFont("STSong-Light", 12)
        for i, line in enumerate(lines):
            canvas.drawString(40, 790 - 30 * i, line)
        canvas.showPage()
    canvas.save()
    repo = Repository(
        Settings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/db.sqlite",
            var_dir=tmp_path / "var",
            lr_allowed_roots=str(tmp_path),
            llm_enabled=False,
        )
    )
    cid = open_agent_case(repo, source, "2026-09-10")
    docs = DocFieldService(repo)
    docs.classify(cid, "D01", "loan_contract", "signed", ["D01:L1.1"])
    assert not docs.submit(cid, "D01", [{"key": "contract_no", "value": "SYNTHETIC-LOAN-1", "refs": ["D01:L1.2"]}])[
        "rejected"
    ]
    return repo, cid, docs


def test_explicit_attachment_preserves_parent_original_pages_and_fields(tmp_path):
    repo, cid, docs = materials(tmp_path)
    before = docs.get_fields(cid, "D01")
    attached = docs.classify(cid, "D01", "board_resolution", "na", ["D01:L2.1"], pages=[2, 3])
    assert attached["doc"] == "D02" and attached["source_pages"] == [2, 3]
    assert docs.get_fields(cid, "D01") == before
    assert "模拟董事会决议附件" in docs.read_pages(cid, "D01", "2")["text"]
    assert "第2页" in docs.read_pages(cid, "D02", "2-3")["text"]
    parent_line, child_line = docs.lines(cid, "D01", 2)[0], docs.lines(cid, "D02", 2)[0]
    assert parent_line.bbox == child_line.bbox and parent_line.text == child_line.text
    assert parent_line.doc_id != child_line.doc_id and child_line.ref == "D02:L2.1"
    assert not docs.search(cid, "主体借款合同", ["D02"])["hits"]
    assert not docs.submit(cid, "D02", [{"key": "resolution_date", "value": "2026-09-01", "refs": ["D02:L2.2"]}])[
        "rejected"
    ]
    with pytest.raises(DocFieldError, match="范围"):
        docs.read_pages(cid, "D02", "1")
    rejected = docs.submit(cid, "D02", [{"key": "resolution_date", "value": "2026-09-01", "refs": ["D02:L1.2"]}])
    assert rejected["rejected"]
    with Session(repo.engine) as session:
        count = len(session.exec(select(ClassificationRow)).all())
    assert not docs.classify(cid, "D01", "board_resolution", "na", ["D01:L2.1"], pages=[2, 3])["created"]
    with Session(repo.engine) as session:
        assert len(session.exec(select(ClassificationRow)).all()) == count
    another = docs.classify(cid, "D01", "payee_account", "na", ["D01:L4.1"], pages=[4])
    assert another["doc"] == "D03" and docs.lines(cid, "D02", 2)[0].doc_id == child_line.doc_id
    for row in docs.documents(cid).values():
        payload = json.loads(row.payload)
        if payload.get("source_pages"):
            assert (
                row.path.endswith("01.pdf")
                and payload["sha256"] == json.loads(docs.documents(cid)["D01"].payload)["sha256"]
            )


def test_attachment_recovery_hints_use_child_id_and_original_page_without_repairing_evidence(tmp_path):
    _, cid, docs = materials(tmp_path)
    attached = docs.classify(cid, "D01", "board_resolution", "na", ["D01:L2.1"], pages=[2, 3])
    assert attached["read_next"] == {"doc": "D02", "pages": "2"}
    assert "D02:L2." in attached["citation_hint"]
    with pytest.raises(DocFieldError, match="范围") as exc:
        docs.read_pages(cid, "D02", "1")
    assert exc.value.details["read_next"] == attached["read_next"]
    assert "D02" in exc.value.hint and "2" in exc.value.hint
    before = docs.get_fields(cid, "D02")
    item = {"key": "resolution_date", "value": "2026-09-01", "refs": ["D01:L2.2"]}
    rejected = docs.submit(cid, "D02", [item])["rejected"]
    assert "D02:L2." in rejected[0]["hint"] and len(rejected[0]["hint"]) <= 40
    assert docs.get_fields(cid, "D02") == before
    item["refs"] = ["D02:L2.2"]
    assert docs.submit(cid, "D02", [item])["accepted"] == ["resolution_date"]


def test_parent_read_prompts_boundary_check_before_registering_a_continuation(tmp_path):
    from loanreview.harness.roles import build_prompt, load_role

    _, cid, docs = materials(tmp_path)
    middle = docs.read_pages(cid, "D01", "2")
    assert middle["next_page"] == 3 and "续页" in middle["boundary_hint"]
    assert "3" in middle["boundary_hint"] and "模拟董事会决议续页" not in middle["text"]
    assert "boundary_hint" not in docs.read_pages(cid, "D01", "4")
    docs.classify(cid, "D01", "board_resolution", "na", ["D01:L2.1"], pages=[2, 3])
    assert "boundary_hint" not in docs.read_pages(cid, "D02", "2")
    prompt = build_prompt(load_role("doc_clerk"), inline_skill=True)
    assert "续页" in prompt and "重复标题" in prompt and "不得自动合并" in prompt


def test_attachment_overlap_and_unrelated_or_nested_evidence_rejected(tmp_path):
    _, cid, docs = materials(tmp_path)
    docs.classify(cid, "D01", "board_resolution", "na", ["D01:L2.1"], pages=[2, 3])
    with pytest.raises(DocFieldError) as overlap:
        docs.classify(cid, "D01", "payee_account", "na", ["D01:L3.1"], pages=[3])
    assert overlap.value.code == "E_CONFLICT"
    with pytest.raises(DocFieldError):
        docs.classify(cid, "D01", "payee_account", "na", ["D01:L1.1"], pages=[4])
    with pytest.raises(DocFieldError, match="嵌套"):
        docs.classify(cid, "D02", "payee_account", "na", ["D02:L2.1"], pages=[2])
