"""单据、文本块与抽取字段。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import BBox, DocType, Evidence


class Document(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_id: str  # f"{case_id}:{sha256[:12]}"
    case_id: str
    doc_type: DocType
    file_name: str
    sha256: str = Field(min_length=64, max_length=64)
    pages: int = Field(ge=1)
    source: Literal["digital", "scanned", "mixed"] = "digital"
    # 合同类单据的版本：审批时留存的版本 vs 客户签署回来的版本，用于 C-CON-004 比对
    version_label: Literal["approved", "signed", "unknown"] = "unknown"
    classify_confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source_doc_id: str | None = None
    source_pages: list[int] | None = None
    source_order: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _source_segment(self) -> Document:
        if self.source_doc_id is None:
            if self.source_pages is not None or self.source_order is not None:
                raise ValueError("source pages/order require a physical source document")
        elif (
            self.source_doc_id == self.doc_id
            or not self.source_pages
            or self.source_order is None
            or self.source_pages != sorted(set(self.source_pages))
            or any(page < 1 or page > self.pages for page in self.source_pages)
        ):
            raise ValueError("logical document must retain valid original page numbers")
        return self


class TextBlock(BaseModel):
    """parsing 层输出的最小单元：一个词或一行，带坐标。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    doc_id: str
    page: int = Field(ge=1)
    block_id: str  # f"{doc_id}:p{page}:{seq}"
    bbox: BBox
    text: str
    source: Literal["text_layer", "ocr"] = "text_layer"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


FieldValue = str | Decimal | date | int | bool | None


class ExtractedField(BaseModel):
    """extraction 层输出。field_key 必须出现在 extraction/specs/<doc_type>.yaml 中。"""

    model_config = ConfigDict(extra="forbid")

    doc_id: str
    field_key: str
    value: FieldValue
    value_type: Literal["str", "decimal", "date", "int", "bool", "null"]
    raw_text: str = ""
    evidence: Evidence | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    extractor: Literal["rule", "llm", "vision", "manual"] = "rule"
