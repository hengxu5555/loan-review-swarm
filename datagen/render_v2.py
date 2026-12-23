"""Two materially different layouts for every supported synthetic document type."""

from math import ceil
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from loanreview.extraction.rule_extractor import load_spec
from loanreview.ingest.classifier import TITLES
from loanreview.schemas.common import DocType

from .amounts import uppercase_money

WATERMARK = "模拟数据 · 仅供测试"
FONT = "STSong-Light"
CONTRACTS = {"loan_contract", "guarantee_contract", "mortgage_contract", "trade_contract"}


def _wrap(text: str, width: float, size: float = 10) -> list[str]:
    lines, current = [], ""
    for char in text:
        if current and pdfmetrics.stringWidth(current + char, FONT, size) > width:
            lines.append(current)
            current = ""
        current += char
    return [*lines, current] if current else lines


def field_rows(document: dict) -> list[tuple[str, str, str]]:
    specs = {field["key"]: field for field in load_spec(document["doc_type"])["fields"]}
    rows = []
    for key, value in document["fields"].items():
        spec = specs.get(key, {})
        label = spec.get("hints", [key])[0]
        if key.startswith("key_clauses."):
            label = "关键条款：" + key.split(".", 1)[1]
        text = "是" if value is True else "否" if value is False else str(value)
        if key == "amount" and document.get("amount_case_conflict"):
            text = "1200000.00"
        rows.append((key, label, text))
        if spec.get("type") == "decimal" and key not in {"rate", "rate_min", "rate_max"}:
            rows.append((key, label + "（大写）", uppercase_money(str(value))))
    return rows


def _seal(canvas: Canvas, document: dict) -> None:
    canvas.setFont(FONT, 9)
    canvas.setFillColor(HexColor("#364655"))
    canvas.drawString(45, 165, "签署区：仅检测模拟图形是否可见，不代表真实授权或印章效力")
    tint = "#edc8c8" if document.get("faint_seal") else "#b53939"
    for x, label, present in ((130, "借款人盖章", document.get("seal", True)), (300, "对方盖章", True)):
        canvas.setFillColor(HexColor("#364655"))
        canvas.drawCentredString(x, 146, label)
        if present:
            canvas.setStrokeColor(HexColor(tint))
            canvas.setFillColor(HexColor(tint))
            canvas.setLineWidth(1.5)
            canvas.circle(x, 98, 34, stroke=1, fill=0)
            canvas.drawCentredString(x, 95, "模拟用章")
    canvas.setFillColor(HexColor("#364655"))
    canvas.setStrokeColor(HexColor("#364655"))
    canvas.drawCentredString(460, 146, "法定代表人签字（模拟图形）")
    signature = canvas.beginPath()
    signature.moveTo(425, 86)
    signature.curveTo(478, 128, 439, 70, 493, 100)
    signature.curveTo(452, 63, 471, 107, 507, 82)
    canvas.drawPath(signature, stroke=1, fill=0)


def render_document(path: Path, document: dict, case_id: str, layout: str) -> tuple[int, dict]:
    if layout not in {"a", "b"}:
        raise ValueError("layout must be a or b")
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))
    logical = [document, *document.get("appended_documents", [])]
    plans = []
    for item in logical:
        rows = field_rows(item)
        count = max(item.get("page_count", 1), ceil(len(rows) / 21))
        # A 12-page contract distributes key values across all 12 pages.
        chunk = ceil(len(rows) / count)
        plans.extend((item, rows[index * chunk : (index + 1) * chunk], index == count - 1) for index in range(count))
    canvas = Canvas(str(path), pagesize=A4, invariant=1, pageCompression=1)
    canvas.setTitle("模拟材料 " + case_id)
    canvas.setAuthor("Synthetic Loan Review Generator v2")
    width, height = A4
    log: dict[str, list[dict]] = {}
    for page, (item, rows, last) in enumerate(plans, 1):
        canvas.setFillColor(HexColor("#f2f5f7" if layout == "a" else "#f7f3eb"))
        canvas.rect(0, height - 95, width, 95, stroke=0, fill=1)
        canvas.setFillColor(HexColor("#a13636"))
        canvas.setFont(FONT, 10)
        watermark = canvas.beginText(42, height - 25)
        watermark.setFont(FONT, 10)
        watermark.textOut("模拟数据")
        watermark.setFont("Helvetica", 10)
        watermark.textOut(" · ")
        watermark.setFont(FONT, 10)
        watermark.textOut("仅供测试")
        canvas.drawText(watermark)
        canvas.setFillColor(HexColor("#18364d"))
        canvas.setFont(FONT, 20)
        title = TITLES[DocType(item["doc_type"])]
        if layout == "a":
            canvas.drawString(42, height - 57, title)
        else:
            canvas.drawCentredString(width / 2, height - 57, title)
        canvas.setFont(FONT, 9)
        version = {"approved": "审批留存版", "signed": "客户签署版", "unknown": "单据原件（模拟）"}[
            item["version_label"]
        ]
        canvas.drawString(42, height - 79, f"版本：{version}")
        canvas.drawRightString(width - 42, height - 79, case_id)
        y = height - 124
        for key, label, text in rows:
            canvas.setFont(FONT, 10)
            canvas.setFillColor(HexColor("#263b48"))
            if layout == "a":
                strings = _wrap(label + "：" + text, width - 92)
                for line in strings:
                    canvas.drawString(46, y, line)
                    log.setdefault(key, []).append(
                        {"page": page, "line_text": line, "doc_id": item["doc_id"], "doc_type": item["doc_type"]}
                    )
                    y -= 15
                y -= 5
            else:
                strings = _wrap(text, width - 233)
                box_height = max(22, len(strings) * 15 + 7)
                canvas.setFillColor(HexColor("#eee8dc"))
                canvas.rect(42, y - box_height + 13, 152, box_height, stroke=0, fill=1)
                canvas.setStrokeColor(HexColor("#b8b0a2"))
                canvas.setLineWidth(0.4)
                canvas.rect(42, y - box_height + 13, width - 84, box_height, stroke=1, fill=0)
                canvas.setFillColor(HexColor("#263b48"))
                canvas.drawString(49, y, label + "：")
                for index, line in enumerate(strings):
                    canvas.drawString(204, y - index * 15, line)
                    rendered = (label + "： " if index == 0 else "") + line
                    log.setdefault(key, []).append(
                        {"page": page, "line_text": rendered, "doc_id": item["doc_id"], "doc_type": item["doc_type"]}
                    )
                y -= box_height
        if y < 205:
            raise ValueError(f"layout overflow: {case_id} {item['doc_type']} page {page}")
        if len(plans) >= 12:
            canvas.setFont(FONT, 9)
            canvas.drawString(45, 205, "本页为模拟分散版式，其他要素请按目录查阅对应页面。")
        if item["doc_type"] in CONTRACTS and last:
            _seal(canvas, item)
            for key, label, x0, x1 in (
                ("borrower_seal", "借款人盖章", 90, 170),
                ("counterparty_seal", "对方盖章", 260, 340),
                ("legal_rep_signature", "法定代表人签字（模拟图形）", 415, 515),
            ):
                field_key = f"seals.{key}"
                log.setdefault(field_key, []).append(
                    {
                        "page": page,
                        "line_text": label,
                        "doc_id": item["doc_id"],
                        "doc_type": item["doc_type"],
                        "kind": "visual_truth",
                        "field_key": field_key,
                        "present": item.get("seal", True) if key == "borrower_seal" else True,
                        "bbox": {"x0": x0, "y0": height - 141, "x1": x1, "y1": height - 60},
                    }
                )
        canvas.setFillColor(HexColor("#65727a"))
        canvas.setFont(FONT, 9)
        canvas.drawString(42, 32, "示例银行 / 所有主体和号码均为虚构")
        canvas.drawRightString(width - 42, 32, f"{page} / {len(plans)}")
        canvas.showPage()
    canvas.save()
    return len(plans), log
