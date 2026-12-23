"""Bounded document tools and auditable, grounded agent field submissions."""

from __future__ import annotations

import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlmodel import Session, SQLModel, select

from loanreview.extraction.seals import PageImage, detect_seals, synthetic_demo_seal_config
from loanreview.fields.assemble import build_facts
from loanreview.fields.grounding import check
from loanreview.fields.normalize import text
from loanreview.fields.spec import load_spec
from loanreview.fields.store import ClassificationRow, FieldSubmissionRow, FieldValueRow
from loanreview.parsing.limits import MaterialError, checked_file, source_digest, validate_image
from loanreview.parsing.ocr import OCRAdapter, OCRUnavailable, TesseractOCR
from loanreview.parsing.render import render_page
from loanreview.schemas import CaseFacts, DocType, Document, Evidence
from loanreview.schemas.common import utcnow
from loanreview.store.agent_models import AgentCaseRow
from loanreview.store.db import transaction
from loanreview.store.models import CaseRow, DocumentRow, RunRow
from loanreview.store.repository import Repository

from .clauses import explicit_clauses
from .errors import DocFieldError
from .limits import AGENT_LIMITS
from .lines import Line, page_lines
from .ocr import ocr_page
from .seals import LABELS, inspect_document
from .segments import create_segment


class FieldInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str = Field(min_length=1, max_length=80)
    value: Any
    refs: list[str] = Field(default_factory=list, max_length=30)
    note: str = Field(default="", max_length=2000)


class DocFieldService:
    def __init__(self, repo: Repository, *, ocr_adapter: OCRAdapter | None = None):
        self.repo = repo
        config = repo.settings
        self.ocr_adapter = ocr_adapter
        if self.ocr_adapter is None and config.ocr_backend == "tesseract":
            self.ocr_adapter = TesseractOCR(
                language=config.ocr_language,
                tessdata_dir=str(config.ocr_tessdata_dir) if config.ocr_tessdata_dir else None,
            )
        SQLModel.metadata.create_all(repo.engine)
        with repo.engine.begin() as connection:
            for table in ("field_submissions", "agent_doc_classifications"):
                for operation in ("UPDATE", "DELETE"):
                    connection.exec_driver_sql(
                        f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{operation.lower()} "
                        f"BEFORE {operation} ON {table} "
                        "BEGIN SELECT RAISE(ABORT, 'append-only field audit'); END"
                    )

    def documents(self, case_id: str) -> dict[str, DocumentRow]:
        with Session(self.repo.engine) as session:
            if session.get(CaseRow, case_id) is None:
                raise DocFieldError("E_NOT_FOUND", "案件不存在")
            rows = session.exec(select(DocumentRow).where(DocumentRow.case_id == case_id)).all()

            def order(row: DocumentRow) -> tuple[bool, int, str]:
                doc = Document.model_validate_json(row.payload)
                return (doc.source_doc_id is not None, doc.source_order or 0, doc.file_name)

            rows = sorted(rows, key=order)
            return {f"D{i:02d}": row for i, row in enumerate(rows, 1)}

    def _document(self, case_id: str, doc: str) -> tuple[DocumentRow, Document]:
        row = self.documents(case_id).get(doc)
        if row is None:
            raise DocFieldError("E_NOT_FOUND", "单据短号不存在")
        document = Document.model_validate_json(row.payload)
        checked_file(Path(row.path), AGENT_LIMITS.max_file_bytes)
        if source_digest(Path(row.path)) != document.sha256:
            raise DocFieldError("E_CONFLICT", "立案后的源材料发生变化，请重新立案")
        return row, document

    def _image(self, row: DocumentRow, page: int) -> PageImage:
        path = Path(row.path)
        if path.suffix.lower() == ".pdf":
            from loanreview.parsing.limits import preflight_pdf

            sizes = preflight_pdf(path, AGENT_LIMITS)
            return PageImage(
                render_page(path, page, scale=2.0, cache_dir=self.repo.settings.var_dir / "pages", limits=AGENT_LIMITS),
                sizes[page - 1],
            )
        validate_image(path, AGENT_LIMITS)
        with Image.open(path) as image:
            dpi = image.info.get("dpi", (72, 72))
            if (
                not isinstance(dpi, tuple)
                or len(dpi) != 2
                or not all(isinstance(v, (int, float)) and 20 <= v <= 2400 for v in dpi)
            ):
                dpi = (72, 72)
            return PageImage(path, (image.width * 72 / dpi[0], image.height * 72 / dpi[1]))

    def lines(self, case_id: str, doc: str, page: int) -> list[Line]:
        row, document = self._document(case_id, doc)
        if not 1 <= page <= document.pages:
            raise DocFieldError("E_INVALID", "页码超出单据范围")
        if document.source_pages is not None and page not in document.source_pages:
            raise DocFieldError(
                "E_INVALID", "该页不属于逻辑附件的已声明范围",
                self._page_hint(doc, document), self._attachment_read(doc, document),
            )
        cache = self.repo.settings.var_dir / "agent_lines" / f"{document.sha256}-p{page}-v1.json"
        lines: list[Line] = []
        if cache.is_file():
            lines = [Line.model_validate(item) for item in json.loads(cache.read_text())]
        elif Path(row.path).suffix.lower() == ".pdf":
            lines = page_lines(Path(row.path), page, document.doc_id, doc)
            cache.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", dir=cache.parent, delete=False) as stream:
                json.dump([line.model_dump(mode="json") for line in lines], stream, ensure_ascii=False)
                temporary = Path(stream.name)
            temporary.replace(cache)
        if sum(len(line.text) for line in lines) < 20:
            try:
                page_image = self._image(row, page)
                return ocr_page(
                    page_image.path,
                    document.doc_id,
                    doc,
                    page,
                    page_image.size_pt,
                    self._ocr_for_case(case_id),
                    self.repo.settings.var_dir / "agent_ocr",
                )
            except OCRUnavailable as exc:
                raise DocFieldError(
                    "E_DEPENDENCY", str(exc), "配置本地OCR后重试；不得从文件名或答案文件推测原文"
                ) from exc
        return [
            line.model_copy(update={"doc_id": document.doc_id, "ref": f"{doc}:L{page}.{line.number}"}) for line in lines
        ]

    def _ocr_for_case(self, case_id: str) -> OCRAdapter | None:
        if self.ocr_adapter is not None or self.repo.settings.ocr_backend != "vlm":
            return self.ocr_adapter
        from loanreview.llm.structured import Usage
        from loanreview.parsing.vlm import VLMOCR
        from loanreview.store.agent_models import AgentCaseRow
        from loanreview.store.models import RunRow

        with Session(self.repo.engine) as session:
            binding = session.get(AgentCaseRow, case_id)
            if binding is None or binding.run_id is None:
                raise DocFieldError("E_STATE", "视觉OCR必须绑定有效案件运行")
            run_id = binding.run_id

        def before_request() -> None:
            with Session(self.repo.engine) as session:
                binding = session.get(AgentCaseRow, case_id)
                run = session.get(RunRow, run_id)
                case = session.get(CaseRow, case_id)
                if (
                    binding is None
                    or binding.run_id != run_id
                    or run is None
                    or run.case_id != case_id
                    or run.mode != "agents"
                    or run.status not in {"running", "completed"}
                    or case is None
                    or case.status == "decided"
                ):
                    raise DocFieldError("E_STATE", "视觉OCR原运行已失效，请重新读取案件状态")
                if run.tokens_in + run.tokens_out >= self.repo.settings.swarm_token_budget:
                    raise DocFieldError("E_LIMIT", "运行模型预算已耗尽，不再调用视觉OCR")

        def record_usage(usage: Usage) -> None:
            # In-flight costs always belong to the captured run, even if a new run
            # starts before the provider response arrives.
            try:
                self.repo.record_swarm_usage(run_id, usage.input_tokens, usage.output_tokens)
            finally:
                if not usage.verified or (not usage.cached and usage.attempts > 0
                                          and usage.input_tokens + usage.output_tokens <= 0):
                    with transaction(self.repo.engine) as session:
                        run = session.get(RunRow, run_id)
                        if run is not None:
                            run.status = "failed"
                            run.error = "视觉OCR未返回可信模型用量，停止本次运行"
                            session.add(run)
                    raise DocFieldError("E_STATE", "视觉OCR用量不可核实，已停止原运行")

        before_request()
        return VLMOCR(self.repo.settings.model_copy(deep=True), before_request=before_request, usage_sink=record_usage)

    @staticmethod
    def _page_hint(doc: str, document: Document) -> str:
        start = (document.source_pages or [1])[0]
        return f"请先用doc_read读{doc}原页{start}，按{doc}:L{start}.行号引用"

    @classmethod
    def _attachment_read(cls, doc: str, document: Document) -> dict:
        if not document.source_pages:
            return {}
        return {
            "read_next": {"doc": doc, "pages": str(document.source_pages[0])},
            "citation_hint": cls._page_hint(doc, document),
        }

    def cited_lines(self, case_id: str, doc: str, refs: list[str]) -> list[Line]:
        pages: dict[int, list[Line]] = {}
        result = []
        for ref in dict.fromkeys(refs):
            match = re.fullmatch(r"(D[0-9]{2}):L([1-9][0-9]*)\.([1-9][0-9]*)", ref)
            if not match or match[1] != doc:
                _, document = self._document(case_id, doc)
                raise DocFieldError(
                    "E_INVALID", "引用不属于当前单据或格式错误",
                    self._page_hint(doc, document), {"ref": ref},
                )
            page = int(match[2])
            if page not in pages:
                pages[page] = self.lines(case_id, doc, page)
            line = next((line for line in pages[page] if line.ref == ref), None)
            if line is None:
                raise DocFieldError("E_INVALID", "引用行不存在", details={"ref": ref})
            result.append(line)
        return result

    def read_pages(self, case_id: str, doc: str, pages: str = "1") -> dict:
        _, document = self._document(case_id, doc)
        match = re.fullmatch(r"([1-9][0-9]*)(?:-([1-9][0-9]*))?", pages)
        if not match:
            raise DocFieldError("E_INVALID", "pages应为1或2-3格式")
        start, end = int(match[1]), int(match[2] or match[1])
        if not start <= end <= document.pages or end - start > 1:
            raise DocFieldError("E_LIMIT", "单次最多读取两页且页码不得越界")
        chunks = []
        for page in range(start, end + 1):
            lines = self.lines(case_id, doc, page)
            marker = "识别文本" if lines and lines[0].source == "ocr" else "文本层"
            chunks.append(f"{doc} {document.file_name} 第{page}页/共{document.pages}页 [{marker}]")
            for line in lines:
                entry = f"L{page}.{line.number} {line.text}"
                if len(json.dumps({"text": "\n".join([*chunks, entry])}, ensure_ascii=False)) > 5200:
                    return {
                        "text": "\n".join(chunks),
                        "next_page": page,
                        "next_line": line.ref,
                        "truncated": True,
                        "hint": "该页超出返回上限，请用doc_search定位后续关键词",
                    }
                chunks.append(entry)
        available = document.source_pages or list(range(1, document.pages + 1))
        next_page = next((page for page in available if page > end), None)
        result = {
            "text": "\n".join(chunks),
            "next_page": next_page,
            "source_doc_id": document.source_doc_id,
            "source_pages": document.source_pages,
        }
        if document.source_doc_id is None and next_page and end > 1:
            result["boundary_hint"] = (
                f"若本页是附件，登记前先核对父单据第{next_page}页是否为续页。"
                "同一附件的全部原页码一次登记，独立材料分开。"
            )
        return result

    def search(self, case_id: str, query: str, docs: list[str] | None = None, limit: int = 20) -> dict:
        if not query.strip() or len(query) > 200 or not 1 <= limit <= 50:
            raise DocFieldError("E_INVALID", "关键词长度或limit不合法")
        selected = docs if docs is not None else list(self.documents(case_id))
        hits, unreadable = [], []
        terms = [text(term) for term in query.split()]
        for doc in selected:
            _, document = self._document(case_id, doc)
            for page in document.source_pages or range(1, document.pages + 1):
                try:
                    lines = self.lines(case_id, doc, page)
                except DocFieldError as exc:
                    if exc.code != "E_DEPENDENCY":
                        raise
                    unreadable.append(f"{doc}:p{page}")
                    continue
                for line in lines:
                    if any(term in text(line.text) for term in terms):
                        entry = {"ref": line.ref, "text": line.text[:1500]}
                        if len(hits) >= limit or len(json.dumps([*hits, entry], ensure_ascii=False)) > 5000:
                            return {"hits": hits, "truncated": True, "unreadable_pages": unreadable[:20]}
                        hits.append(entry)
        return {"hits": hits, "truncated": False, "unreadable_pages": unreadable[:20]}

    def field_spec(self, doc_type: str) -> dict:
        result = {"doc_type": doc_type, "fields": [item.model_dump() for item in load_spec(doc_type)]}
        if doc_type == "other":
            result["hint"] = "补充材料保留原文，无自动事实投射；关键材料不能以other代替"
        return result

    def _writable(self, session: Session, case_id: str) -> CaseRow:
        row = session.get(CaseRow, case_id)
        if row is None:
            raise DocFieldError("E_NOT_FOUND", "案件不存在")
        if row.status == "decided":
            raise DocFieldError("E_STATE", "已定稿案件不可修改材料录入")
        # This helper is used only inside actual write transactions. Invalidating
        # the draft in the same DB transaction closes a cross-process finalize race.
        row.report_json = None
        if row.status in {"drafted", "awaiting_human"}:
            row.status = "reviewing"
        session.add(row)
        return row

    def classify(
        self,
        case_id: str,
        doc: str,
        doc_type: str,
        version: str,
        evidence: list[str],
        actor: str = "doc_clerk",
        *,
        pages: list[int] | None = None,
    ) -> dict:
        if actor != "doc_clerk":
            raise DocFieldError("E_ACTOR", "只有单据录入员可以分类")
        try:
            kind = DocType(doc_type)
        except ValueError as exc:
            raise DocFieldError("E_INVALID", "未知单据类型") from exc
        load_spec(kind.value)
        if (
            not evidence
            or version not in {"approved", "signed", "na"}
            or (
                kind in {DocType.LOAN_CONTRACT, DocType.GUARANTEE_CONTRACT, DocType.MORTGAGE_CONTRACT}
                and version == "na"
            )
        ):
            raise DocFieldError("E_INVALID", "分类须引用原文，合同须明确版本")
        cited = self.cited_lines(case_id, doc, evidence)
        row, original = self._document(case_id, doc)
        if pages is not None:
            if kind == original.doc_type or not pages or any(line.page not in pages for line in cited):
                raise DocFieldError("E_INVALID", "附件须为不同类型，且分类引用必须位于声明页范围内")
            with transaction(self.repo.engine) as session:
                current = session.get(DocumentRow, row.doc_id)
                if current is None or current.payload != row.payload:
                    raise DocFieldError("E_CONFLICT", "分类期间父单据发生变化")
                child_row, created = create_segment(
                    session,
                    current,
                    kind,
                    "unknown" if version == "na" else version,
                    pages,
                    min(line.confidence for line in cited),
                )
                child = Document.model_validate_json(child_row.payload)
                if created:
                    case = self._writable(session, case_id)
                    facts = CaseFacts.model_validate_json(case.facts_json)
                    facts.documents.append(child)
                    case.facts_json = facts.model_dump_json()
                    session.add(case)
                    session.add(
                        ClassificationRow(
                            case_id=case_id,
                            doc_id=child.doc_id,
                            actor=actor,
                            at=utcnow().isoformat(),
                            payload=json.dumps(
                                {
                                    "doc_type": doc_type,
                                    "version": version,
                                    "evidence": evidence,
                                    "source_doc_id": original.doc_id,
                                    "source_pages": child.source_pages,
                                },
                                ensure_ascii=False,
                            ),
                        )
                    )
            short = next(short for short, item in self.documents(case_id).items() if item.doc_id == child.doc_id)
            return {
                "doc": short,
                "doc_type": doc_type,
                "version": version,
                "source_doc": doc,
                "source_pages": child.source_pages,
                "created": created,
                "field_spec": "用field_spec查看附件字段规格",
                **self._attachment_read(short, child),
            }
        updated = original.model_copy(
            update={
                "doc_type": kind,
                "version_label": "unknown" if version == "na" else version,
                "classify_confidence": min(line.confidence for line in cited),
            }
        )
        with transaction(self.repo.engine) as session:
            case = self._writable(session, case_id)
            current = session.get(DocumentRow, row.doc_id)
            if current is None:
                raise DocFieldError("E_NOT_FOUND", "单据不存在")
            if current.payload != row.payload:
                raise DocFieldError("E_CONFLICT", "分类期间单据已被其他提交修改，请重新读取")
            if kind in {
                DocType.CREDIT_APPROVAL,
                DocType.DRAWDOWN_APPLICATION,
                DocType.ENTRUSTED_PAYMENT_APPLICATION,
                DocType.PAYEE_LICENSE,
                DocType.PAYEE_ACCOUNT,
            }:
                others = session.exec(select(DocumentRow).where(DocumentRow.case_id == case_id)).all()
                if any(
                    other.doc_id != row.doc_id and Document.model_validate_json(other.payload).doc_type == kind
                    for other in others
                ):
                    raise DocFieldError("E_CONFLICT", "该类型已有一份单据，必须先明确版本取舍再分类")
            if (
                session.exec(
                    select(FieldValueRow).where(FieldValueRow.case_id == case_id, FieldValueRow.doc_id == row.doc_id)
                ).first()
                and original.doc_type != kind
            ):
                raise DocFieldError("E_CONFLICT", "已录入字段的单据不能改为其他类型")
            current.payload = updated.model_dump_json()
            session.add(current)
            facts = CaseFacts.model_validate_json(case.facts_json)
            facts.documents = [updated if item.doc_id == updated.doc_id else item for item in facts.documents]
            case.facts_json = facts.model_dump_json()
            session.add(case)
            session.add(
                ClassificationRow(
                    case_id=case_id,
                    doc_id=row.doc_id,
                    actor=actor,
                    at=utcnow().isoformat(),
                    payload=json.dumps(
                        {"doc_type": doc_type, "version": version, "evidence": evidence}, ensure_ascii=False
                    ),
                )
            )
        return {"doc": doc, "doc_type": doc_type, "version": version, "field_spec": "用field_spec查看该类型字段规格"}

    def _values(self, case_id: str) -> list[dict]:
        with Session(self.repo.engine) as session:
            return [
                json.loads(row.payload)
                for row in session.exec(select(FieldValueRow).where(FieldValueRow.case_id == case_id)).all()
            ]

    def missing_required(self, case_id: str) -> dict[str, list[str]]:
        values = {(item["doc_id"], item["key"]) for item in self._values(case_id)}
        with Session(self.repo.engine) as session:
            classified = {
                row.doc_id
                for row in session.exec(select(ClassificationRow).where(ClassificationRow.case_id == case_id)).all()
            }
        result = {}
        for short, row in self.documents(case_id).items():
            doc = Document.model_validate_json(row.payload)
            if doc.doc_type == DocType.OTHER and doc.doc_id not in classified:
                result[short] = ["__classification__"]
                continue
            absent = [
                spec.key
                for spec in load_spec(doc.doc_type.value)
                if spec.required and (doc.doc_id, spec.key) not in values
            ]
            if absent:
                result[short] = absent
        return result

    def submit(self, case_id: str, doc: str, fields: list[dict], actor: str = "doc_clerk") -> dict:
        if actor != "doc_clerk":
            raise DocFieldError("E_ACTOR", "只有单据录入员可以提交字段")
        if not 1 <= len(fields) <= 30 or len(json.dumps(fields, ensure_ascii=False)) > 50000:
            raise DocFieldError("E_LIMIT", "每次只允许1至30个字段且内容必须有界")
        row, document = self._document(case_id, doc)
        specs = {item.key: item for item in load_spec(document.doc_type.value)}
        accepted, rejected = [], []
        for index, raw in enumerate(fields):
            key = str(raw.get("key", "")) if isinstance(raw, dict) else ""
            try:
                item = FieldInput.model_validate(raw)
                if item.key not in specs:
                    raise DocFieldError(
                        "E_INVALID", "字段key不在该单据类型规格中", details={"allowed_keys": list(specs)}
                    )
                refs = list(item.refs)
                if specs[item.key].type == "list" and isinstance(item.value, list):
                    for entry in item.value:
                        if isinstance(entry, dict) and isinstance(entry.get("refs"), list):
                            if len(entry["refs"]) > 30 or any(not isinstance(ref, str) for ref in entry["refs"]):
                                raise DocFieldError("E_INVALID", "每条明细refs须为至多30个原文引用字符串")
                            refs.extend(entry["refs"])
                if len(refs) > 300:
                    raise DocFieldError("E_LIMIT", "单字段引用不得超过300行")
                cited = self.cited_lines(case_id, doc, refs)
                result = check(specs[item.key], item.value, cited, item.note)
                if not result.accepted:
                    raise DocFieldError(result.code, result.reason, result.hint)
                value = json.loads(json.dumps(result.value, default=str, ensure_ascii=False))
                evidence = (
                    Evidence(
                        doc_id=document.doc_id,
                        page=cited[0].page,
                        bbox=cited[0].bbox,
                        text=cited[0].text[:2000],
                        field_key=item.key,
                        ref=cited[0].ref,
                    )
                    if cited
                    else None
                )
                payload = {
                    "doc_id": document.doc_id,
                    "key": item.key,
                    "value": value,
                    "refs": list(dict.fromkeys(refs)),
                    "note": item.note,
                    "text": "\n".join(line.text for line in cited),
                    "confidence": result.confidence,
                    "grounding": result.grounding,
                    "evidence": evidence.model_dump(mode="json") if evidence else None,
                    "line_evidence": {
                        line.ref: Evidence(
                            doc_id=document.doc_id,
                            page=line.page,
                            bbox=line.bbox,
                            text=line.text[:2000],
                            field_key=item.key,
                            ref=line.ref,
                        ).model_dump(mode="json")
                        for line in cited
                    },
                }
                with transaction(self.repo.engine) as session:
                    self._writable(session, case_id)
                    current = session.get(DocumentRow, row.doc_id)
                    if current is None or current.payload != row.payload:
                        raise DocFieldError("E_CONFLICT", "提交期间单据分类发生变化，请重新读取规格")
                    old = session.get(FieldValueRow, (case_id, row.doc_id, item.key))
                    if old and json.loads(old.payload)["value"] != value and not item.note:
                        raise DocFieldError("E_CONFLICT", "与已接受值冲突", "如原文矛盾，请依字段规格选值并用note说明")
                    session.add(
                        FieldValueRow(
                            case_id=case_id,
                            doc_id=row.doc_id,
                            key=item.key,
                            payload=json.dumps(payload, ensure_ascii=False),
                        )
                        if old is None
                        else self._replace(old, payload)
                    )
                    self._audit(session, case_id, row.doc_id, key, actor, raw, True, "", "")
                accepted.append(key)
            except (DocFieldError, ValidationError, MaterialError) as exc:
                error = exc if isinstance(exc, DocFieldError) else DocFieldError("E_INVALID", "提交格式或源证据无效")
                with transaction(self.repo.engine) as session:
                    self._audit(session, case_id, row.doc_id, key, actor, raw, False, error.code, error.message)
                rejected.append(
                    {
                        "index": index,
                        "key": key if key in specs else "(unknown)",
                        "code": error.code,
                        "reason": error.message[:60],
                        "hint": error.hint[:40],
                    }
                )
        stored = {item["key"]: item for item in self._values(case_id) if item["doc_id"] == row.doc_id}
        return {
            "accepted": accepted,
            "rejected": rejected,
            "required_missing": [
                key
                for key, spec in specs.items()
                if spec.required and (key not in stored or stored[key]["value"] is None)
            ],
            "unsubmitted_required": [key for key, spec in specs.items() if spec.required and key not in stored],
        }

    @staticmethod
    def _replace(old: FieldValueRow, payload: dict) -> FieldValueRow:
        old.payload = json.dumps(payload, ensure_ascii=False)
        return old

    @staticmethod
    def _audit(
        session: Session,
        case_id: str,
        doc_id: str,
        key: str,
        actor: str,
        raw: object,
        accepted: bool,
        code: str,
        reason: str,
    ) -> None:
        binding = session.get(AgentCaseRow, case_id)
        run = session.get(RunRow, binding.run_id) if binding is not None and binding.run_id else None
        run_id = run.run_id if (run is not None and run.case_id == case_id
                               and run.mode == "agents" and run.status == "running") else None
        session.add(
            FieldSubmissionRow(
                case_id=case_id,
                run_id=run_id,
                doc_id=doc_id,
                key=key,
                actor=actor,
                at=utcnow().isoformat(),
                input_json=json.dumps(raw, ensure_ascii=False),
                accepted=accepted,
                code=code,
                reason=reason,
            )
        )

    def get_fields(self, case_id: str, doc: str | None = None, keys: list[str] | None = None, offset: int = 0) -> dict:
        if offset < 0:
            raise DocFieldError("E_INVALID", "offset不得小于零")
        mapping = {row.doc_id: short for short, row in self.documents(case_id).items()}
        if doc is not None:
            self._document(case_id, doc)
        values = sorted(
            (
                item
                for item in self._values(case_id)
                if (doc is None or mapping[item["doc_id"]] == doc) and (keys is None or item["key"] in keys)
            ),
            key=lambda item: (mapping[item["doc_id"]], item["key"]),
        )
        entries = []
        missing = self.missing_required(case_id)
        if doc is not None:
            missing = {doc: missing[doc]} if doc in missing else {}
        missing_omitted = len(json.dumps(missing, ensure_ascii=False)) > 1500
        if missing_omitted:
            missing = {}
        remaining = 5500 - len(json.dumps(missing, ensure_ascii=False))
        for item in values[offset:]:
            entry = {
                "doc": mapping[item["doc_id"]],
                "key": item["key"],
                "value": item["value"],
                "refs": item["refs"],
                "text": item["text"][:1200],
                "note": item["note"],
                "grounding": item["grounding"],
                "confidence": item["confidence"],
            }
            if len(entries) >= 50 or len(json.dumps([*entries, entry], ensure_ascii=False)) > remaining:
                if not entries:
                    raise DocFieldError(
                        "E_LIMIT",
                        "该字段包含过多明细，不能在单次工具返回中完整展示",
                        "使用原文引用逐页核对；原始字段和审计记录仍完整保存",
                    )
                break
            entries.append(entry)
        result = {
            "fields": entries,
            "next": offset + len(entries) if offset + len(entries) < len(values) else None,
        }
        if missing_omitted:
            result["missing_hint"] = "未提交必填字段清单较长，请按doc查询；本返回不表示必填已完成"
        else:
            result["unsubmitted_required"] = missing
        return result

    def inspect_seals(self, case_id: str, doc: str, actor: str = "doc_clerk") -> dict:
        if actor not in {"doc_clerk", "contract_reviewer"}:
            raise DocFieldError("E_ACTOR", "该角色无权检查签章")
        row, document = self._document(case_id, doc)
        if document.doc_type not in {
            DocType.LOAN_CONTRACT,
            DocType.GUARANTEE_CONTRACT,
            DocType.MORTGAGE_CONTRACT,
            DocType.TRADE_CONTRACT,
        }:
            raise DocFieldError("E_INVALID", "签章检测仅适用于已分类合同")
        # Only a trusted synthetic case explicitly enabled by server config may
        # use the fixed fixture ROI. Unknown uploaded layouts remain unknown.
        trusted = False
        for split in ("dev", "evolution"):
            expected = self.repo.settings.data_dir / split / case_id / "docs" / document.file_name
            trusted |= Path(row.path).resolve() == expected.resolve()
        label_refs: dict[str, str | None] = {}
        available_pages = document.source_pages or list(range(1, document.pages + 1))
        page = available_pages[-1]
        if self.repo.settings.demo_seal_detection and trusted:
            fields = detect_seals(document, {page: self._image(row, page)}, synthetic_demo_seal_config())
        else:
            selected_lines = []
            for candidate in reversed(available_pages):
                try:
                    candidate_lines = self.lines(case_id, doc, candidate)
                except DocFieldError as exc:
                    if exc.code != "E_DEPENDENCY":
                        raise
                    continue
                if candidate == available_pages[-1]:
                    selected_lines = candidate_lines
                if any(re.search(pattern, line.text) for pattern in LABELS.values() for line in candidate_lines):
                    page, selected_lines = candidate, candidate_lines
                    break
            observations = inspect_document(document, selected_lines, self._image(row, page))
            fields = [observation.field for observation in observations]
            label_refs = {observation.field.field_key: observation.label_ref for observation in observations}
        with transaction(self.repo.engine) as session:
            self._writable(session, case_id)
            for field in fields:
                payload = {
                    "doc_id": row.doc_id,
                    "key": field.field_key,
                    "value": field.value,
                    "refs": [label_refs[field.field_key]] if label_refs.get(field.field_key) else [],
                    "text": field.evidence.text if field.evidence else "",
                    "note": "仅图像可见性，不验证真伪",
                    "grounding": "image",
                    "confidence": field.confidence,
                    "evidence": field.evidence.model_dump(mode="json") if field.evidence else None,
                }
                old = session.get(FieldValueRow, (case_id, row.doc_id, field.field_key))
                session.add(
                    FieldValueRow(
                        case_id=case_id,
                        doc_id=row.doc_id,
                        key=field.field_key,
                        payload=json.dumps(payload, ensure_ascii=False),
                    )
                    if old is None
                    else self._replace(old, payload)
                )
                self._audit(session, case_id, row.doc_id, field.field_key, actor, payload, True, "", "图像可见性")
        return {
            "page": page,
            "regions": [
                {
                    "role": field.field_key.removeprefix("seals."),
                    "label_ref": label_refs.get(field.field_key),
                    "present": field.value,
                    "confidence": field.confidence,
                }
                for field in fields
            ],
            "scope": "可见性，非鉴真",
            "needs_human": any(field.value is None for field in fields),
        }

    def build_facts(self, case_id: str) -> tuple[CaseFacts, str]:
        documents = [Document.model_validate_json(row.payload) for row in self.documents(case_id).values()]
        current = self.repo.facts(case_id)
        facts, _ = build_facts(case_id, current.review_date, documents, self._values(case_id))
        facts.entrusted_payment_threshold = current.entrusted_payment_threshold
        facts.invoice_registry = current.invoice_registry
        facts.allow_invoice_deferral = current.allow_invoice_deferral
        facts.approval_conditions = current.approval_conditions
        short_ids = {row.doc_id: short for short, row in self.documents(case_id).items()}
        document_index = {doc.doc_id: doc for doc in documents}
        for contract in facts.loan_contracts:
            lines = []
            unreadable = False
            document = document_index[contract.doc_id]
            for number in document.source_pages or range(1, document.pages + 1):
                try:
                    lines.extend(self.lines(case_id, short_ids[contract.doc_id], number))
                except DocFieldError as exc:
                    if exc.code != "E_DEPENDENCY":
                        raise
                    unreadable = True
            contract.key_clauses = explicit_clauses(lines)
            if unreadable:
                contract.key_clauses = {
                    key: fact.model_copy(update={"confidence": min(fact.confidence, 0.5)})
                    for key, fact in contract.key_clauses.items()
                }
        import hashlib

        payload = json.dumps(facts.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return facts, hashlib.sha256(payload.encode()).hexdigest()
