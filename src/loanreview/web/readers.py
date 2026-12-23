"""Evidence views never trigger OCR or a model request."""

import json

from sqlmodel import Session, select

from loanreview.docs.errors import DocFieldError
from loanreview.docs.service import DocFieldService
from loanreview.fields.store import FieldSubmissionRow, FieldValueRow
from loanreview.parsing.ocr import OCRUnavailable, TesseractOCR
from loanreview.parsing.vlm import VLMOCR
from loanreview.schemas import Document

from .errors import error
from .manager import Manager, Run, digest


class CachedOCR:
    def __init__(self, fingerprint: str):
        self.fingerprint = fingerprint

    def recognize(self, *args, **kwargs):
        raise OCRUnavailable("本页尚无已生成的OCR证据；证据浏览不会触发模型或OCR请求")


def service(manager: Manager, run: Run) -> DocFieldService:
    repo = manager.repository(run)
    fingerprint = "web-no-ocr"
    if repo.settings.ocr_backend == "vlm":
        fingerprint = VLMOCR(repo.settings).fingerprint
    elif repo.settings.ocr_backend == "tesseract":
        fingerprint = TesseractOCR(
            language=repo.settings.ocr_language, tessdata_dir=repo.settings.ocr_tessdata_dir
        ).fingerprint
    return DocFieldService(repo, ocr_adapter=CachedOCR(fingerprint))


def documents(manager: Manager, run: Run) -> dict:
    if not run.summary["case_id"]:
        return {"items": [], "count": 0}
    items = []
    for short, row in service(manager, run).documents(run.summary["case_id"]).items():
        doc = Document.model_validate_json(row.payload)
        items.append(
            {
                "id": short,
                "doc_id": doc.doc_id,
                "file_name": doc.file_name,
                "doc_type": doc.doc_type,
                "pages": doc.pages,
                "version_label": doc.version_label,
                "source_pages": doc.source_pages,
            }
        )
    return {"items": items, "count": len(items)}


def page(manager: Manager, run: Run, doc: str, number: int):
    srv = service(manager, run)
    row, document = srv._document(run.summary["case_id"], doc)
    if not 1 <= number <= document.pages or (document.source_pages and number not in document.source_pages):
        raise error(422, "INVALID_PAGE", "页码不在当前单据范围内")
    image = srv._image(row, number)
    warning = None
    try:
        lines = srv.lines(run.summary["case_id"], doc, number)
    except DocFieldError:
        lines, warning = [], "本页尚无可用的原文行号；可查看原图，浏览操作不触发OCR。"
    return image.path, {
        "doc_id": document.doc_id,
        "page": number,
        "width": image.size_pt[0],
        "height": image.size_pt[1],
        "lines": [line.model_dump(mode="json") for line in lines],
        "warning": warning,
        "image_url": f"/api/v2/runs/{run.summary['id']}/documents/{doc}/pages/{number}/image",
    }


def fields(manager: Manager, run: Run, doc: str):
    srv = service(manager, run)
    row, _ = srv._document(run.summary["case_id"], doc)
    with Session(manager.repository(run).engine) as session:
        values = session.exec(
            select(FieldValueRow).where(FieldValueRow.case_id == row.case_id, FieldValueRow.doc_id == row.doc_id)
        ).all()
        history = session.exec(
            select(FieldSubmissionRow).where(
                FieldSubmissionRow.case_id == row.case_id, FieldSubmissionRow.doc_id == row.doc_id
            )
        ).all()
        items = [json.loads(value.payload) for value in values]
        return {
            "items": items,
            "count": len(items),
            "history": [
                {
                    "id": item.id,
                    "key": item.key,
                    "actor": item.actor,
                    "at": item.at,
                    "accepted": item.accepted,
                    "code": item.code,
                    "reason": item.reason,
                    "input": json.loads(item.input_json),
                }
                for item in history
            ],
        }


def report(manager: Manager, run: Run) -> dict:
    repo = manager.repository(run)
    cid = run.summary["case_id"]
    if cid is None:
        return {"available": False, "status": "not_started", "report": None, "html_url": None, "markdown_url": None}
    status = repo.detail(cid).case.status
    try:
        value = repo.report(cid)
    except (KeyError, ValueError):
        value = None
    base = f"/api/v2/runs/{run.summary['id']}/report"
    return {
        "available": value is not None,
        "status": "finalized" if value and status == "decided" else "draft" if value else "unavailable",
        "case_status": status,
        "revision": digest(value.model_dump_json()) if value else None,
        "report": value,
        "html_url": base + ".html" if value else None,
        "markdown_url": base + ".md" if value else None,
    }
