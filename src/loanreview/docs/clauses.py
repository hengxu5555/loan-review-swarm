"""Read explicit clause anchors for version comparison; agents cannot submit them."""

import re
import unicodedata

from loanreview.schemas import Evidence, Fact

from .lines import Line

ANCHOR = re.compile(r"^(?:关键条款\s*[:：]?\s*)?(第[0-9一二三四五六七八九十百零〇]+条)(?:约定)?\s*[:：、.]?\s*(.*)$")
BOUNDARY = re.compile(r"^(?:签署|签订|借款人|贷款人|保证人|法定代表人|附件|示例银行|合同编号|版本|第.{1,5}页)")


def explicit_clauses(lines: list[Line]) -> dict[str, Fact[str]]:
    """Only uniquely anchored paragraphs are usable; ambiguous continuations stay low confidence."""
    result: dict[str, Fact[str]] = {}
    for index, line in enumerate(lines):
        match = ANCHOR.fullmatch(unicodedata.normalize("NFKC", line.text).strip())
        if not match:
            continue
        key, body = match.groups()
        evidence = Evidence(
            doc_id=line.doc_id,
            page=line.page,
            bbox=line.bbox,
            text=line.text[:2000],
            field_key=f"key_clauses.{key}",
            ref=line.ref,
        )
        confidence = line.confidence if body.strip() and len(line.text) <= 2000 else 0
        # A nearby continuation without a new anchor has not been segmented reliably.
        # Do not claim complete agreement based only on the first physical line.
        if index + 1 < len(lines):
            following = lines[index + 1]
            if (
                following.page == line.page
                and 0 <= following.bbox.y0 - line.bbox.y1 <= 22
                and not ANCHOR.fullmatch(following.text.strip())
                and not BOUNDARY.match(following.text.strip())
            ):
                confidence = min(confidence, 0.5)
        if key in result:
            result[key] = Fact[str](value=None, evidence=evidence, confidence=0)
        else:
            result[key] = Fact[str](value=body.strip() or None, evidence=evidence, confidence=confidence)
    return result
