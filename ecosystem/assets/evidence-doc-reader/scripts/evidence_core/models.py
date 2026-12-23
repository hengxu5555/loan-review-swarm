"""Only generic page/box schemas; no loan facts or business rules."""

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class BBox(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    x0: float
    y0: float
    x1: float
    y1: float

    @model_validator(mode="after")
    def bounds(self):
        if not all(math.isfinite(v) for v in (self.x0, self.y0, self.x1, self.y1)) or not (
            0 <= self.x0 <= self.x1 and 0 <= self.y0 <= self.y1
        ):
            raise ValueError("Invalid page coordinates")
        return self


class TextBlock(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    doc_id: str
    page: int = Field(ge=1)
    block_id: str
    bbox: BBox
    text: str
    source: Literal["text_layer", "ocr"] = "text_layer"
    confidence: float = Field(default=1, ge=0, le=1)
