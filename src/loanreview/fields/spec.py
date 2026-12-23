from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from loanreview.docs.errors import DocFieldError


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    key: str
    label: str
    type: Literal["text", "org", "amount", "rate", "date", "months", "bool", "list"]
    required: bool
    hints: list[str]
    rule: str = ""


def load_spec(doc_type: str) -> list[FieldSpec]:
    root = Path(__file__).parent / "specs"
    path = next((path for path in root.glob("*.yaml") if path.stem == doc_type), None)
    if path is None:
        raise DocFieldError(
            "E_INVALID", "没有该类型的录入规格", details={"allowed": sorted(p.stem for p in root.glob("*.yaml"))}
        )
    return [FieldSpec.model_validate(item) for item in yaml.safe_load(path.read_text())["fields"]]
