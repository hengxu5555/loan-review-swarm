"""Explicit logical attachments retain their physical file and original page coordinates."""

from hashlib import sha256

from sqlmodel import Session, select

from loanreview.schemas import DocType, Document
from loanreview.store.models import DocumentRow

from .errors import DocFieldError


def create_segment(
    session: Session,
    source: DocumentRow,
    kind: DocType,
    version: str,
    pages: list[int],
    confidence: float,
) -> tuple[DocumentRow, bool]:
    parent = Document.model_validate_json(source.payload)
    if parent.source_doc_id is not None:
        raise DocFieldError("E_INVALID", "附件必须引用物理父单据，不能嵌套派生")
    if not pages or any(type(page) is not int or page < 1 or page > parent.pages for page in pages):
        raise DocFieldError("E_INVALID", "附件页码必须属于物理父单据")
    pages = sorted(set(pages))
    rows = session.exec(select(DocumentRow).where(DocumentRow.case_id == source.case_id)).all()
    documents = [Document.model_validate_json(row.payload) for row in rows]
    for row, document in zip(rows, documents, strict=True):
        if document.source_doc_id == parent.doc_id and set(document.source_pages or []) & set(pages):
            if document.source_pages == pages and document.doc_type == kind and document.version_label == version:
                return row, False
            raise DocFieldError("E_CONFLICT", "该页范围已有逻辑单据，不得重叠或改用其他分类")
    if len(rows) >= 99:
        raise DocFieldError("E_LIMIT", "物理与逻辑单据合计不得超过99份")
    singletons = {
        DocType.CREDIT_APPROVAL,
        DocType.DRAWDOWN_APPLICATION,
        DocType.ENTRUSTED_PAYMENT_APPLICATION,
        DocType.PAYEE_LICENSE,
        DocType.PAYEE_ACCOUNT,
    }
    if kind in singletons and any(document.doc_type == kind for document in documents):
        raise DocFieldError("E_CONFLICT", "该单例类型已有单据，需先明确版本取舍")
    digest = sha256(f"{parent.doc_id}:{pages}".encode()).hexdigest()[:12]
    child = parent.model_copy(
        update={
            "doc_id": f"{parent.doc_id}:part:{digest}",
            "doc_type": kind,
            "version_label": version,
            "classify_confidence": confidence,
            "source_doc_id": parent.doc_id,
            "source_pages": pages,
            "source_order": 1 + max((document.source_order or 0 for document in documents), default=0),
        }
    )
    child = Document.model_validate(child.model_dump())
    row = DocumentRow(
        doc_id=child.doc_id,
        case_id=source.case_id,
        payload=child.model_dump_json(),
        path=source.path,
        blocks_json=source.blocks_json,
    )
    session.add(row)
    return row, True
