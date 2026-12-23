"""Conservative candidate grouping, not semantic extraction or rule approval.

The caller supplies actual numbered lines; this module never reads a filename,
business fact, ground truth or model. Even full detected coverage requires review.
"""

import argparse
import json
import re
import unicodedata

HEADING = re.compile(
    r"^(?:[一二三四五六七八九十0-9]+[、.]\s*)?"
    r"(?:放款前提条件|放款条件|提款条件|用款条件|前提条件|其他要求)[：:]?\s*(.*)$"
)
BOUNDARY = re.compile(r"^(?:批复日期|审批日期|批准日期|签发日期|落款日期|联系人)[：:]")
NUMBER = re.compile(r"^(?:\d+[.、)]|[（(]\d+[）)]|[一二三四五六七八九十]+[、.])\s*")
OBLIGATION = re.compile(
    r"放款前|提款前|须|需|应当|方可|不得|仅用于|"
    r"(?:提供|提交|取得|办理|落实|完成).{0,60}(?:决议|材料|证明|登记|质押|抵押|后)"
)
LINE_REF = re.compile(r"(D[0-9]+):L([1-9][0-9]*)\.([1-9][0-9]*)")
PAGE_MARK = re.compile(r"第\s*[0-9]+\s*页|模拟数据\s*(?:·\s*)?仅供测试")
FOOTER = re.compile(
    r"示例银行\s*/\s*(?:全部|所有)主体(?:与|和)号码均为虚构"
    r"(?:\s*/\s*数字\s*PDF\s*测试样本)?"
    r"(?:\s*\|\s*(?P<count>[0-9]+\s*/\s*[0-9]+))?"
)
PAGE_COUNT = re.compile(r"\|?\s*([1-9][0-9]*)\s*/\s*([1-9][0-9]*)")


def _split_page_numbers(lines: list[dict]) -> set[int]:
    """Validate all source lines, then identify counts split off a synthetic footer."""
    if not isinstance(lines, list) or len(lines) > 5000:
        raise ValueError("Input must be bounded numbered original lines")
    seen = set()
    pages = {}
    possible = []
    previous_footer = None
    for index, line in enumerate(lines):
        if (
            not isinstance(line, dict)
            or not isinstance(line.get("text"), str)
            or not isinstance(line.get("ref"), str)
            or len(line["text"]) > 20000
        ):
            raise ValueError("Invalid original line")
        ref = LINE_REF.fullmatch(line["ref"])
        if not ref:
            raise ValueError("Invalid original line")
        if line["ref"] in seen:
            raise ValueError("Duplicate original ref")
        seen.add(line["ref"])
        doc, page, row = ref.groups()
        pages.setdefault(doc, {})[page] = index
        text = line["text"].strip()
        if previous_footer == (doc, page, row):
            count = PAGE_COUNT.fullmatch(text)
            if count and count[1] == page:
                possible.append((index, doc, page, count[2]))
        footer = FOOTER.fullmatch(text)
        previous_footer = None
        # A complete input is capped at 5,000 lines. Leave longer IDs untouched.
        if footer and not footer["count"] and len(row) <= 4:
            previous_footer = (doc, page, str(int(row) + 1))

    # The input must contain each document in full. Missing page numbers make
    # inferred totals unreliable, so keep every ambiguous fraction for review.
    totals = {
        doc: str(len(last_indices))
        for doc, last_indices in pages.items()
        if all(page == str(n) for n, page in enumerate(last_indices, start=1))
    }
    return {
        index
        for index, doc, page, total in possible
        if pages[doc][page] == index and totals.get(doc) == total
    }


def candidates(lines: list[dict]) -> list[dict]:
    split_numbers = _split_page_numbers(lines)
    result = []
    section, can_continue, current_doc = False, False, None
    for index, line in enumerate(lines):
        doc = line["ref"].split(":", 1)[0]
        if doc != current_doc:
            section, can_continue, current_doc = False, False, doc
        text = line["text"].strip()
        if not text or index in split_numbers or PAGE_MARK.fullmatch(text) or FOOTER.fullmatch(text):
            continue
        if BOUNDARY.match(text):
            section, can_continue = False, False
            continue
        title = HEADING.match(text)
        if title:
            section, can_continue = True, False
            text = title[1].strip()
            if not text:
                continue
        continuation = bool(
            result
            and can_continue
            and not NUMBER.match(text)
            and (
                not result[-1]["text"].endswith(("。", "；", ";", "."))
                or text.startswith(("且", "并", "以及", "同时", "续"))
            )
        )
        if not (section or OBLIGATION.search(text) or continuation):
            continue
        if continuation:
            result[-1]["text"] += text
            result[-1]["refs"].append(line["ref"])
            result[-1]["confidence"] = min(result[-1]["confidence"], line.get("confidence", 1))
        else:
            result.append(
                {
                    "text": text,
                    "refs": [line["ref"]],
                    "requires_review": True,
                    "confidence": line.get("confidence", 1),
                }
            )
        can_continue = True
    return result


def validate_coverage(submitted: list[dict], original_lines: list[dict]) -> dict:
    expected = candidates(original_lines)
    if not expected:
        return {"covered": False, "reason": "empty_requires_full_review"}
    if not isinstance(submitted, list) or len(submitted) != len(expected):
        return {"covered": False, "reason": "candidate_count_differs"}

    def normalize(value):
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))

    for supplied, original in zip(submitted, expected, strict=True):
        if (
            not isinstance(supplied, dict)
            or not isinstance(supplied.get("text"), str)
            or supplied.get("refs") != original["refs"]
            or normalize(supplied["text"]) != normalize(original["text"])
        ):
            return {"covered": False, "reason": "original_text_or_refs_changed"}
    return {"covered": True, "scope": "detected_candidates_only", "requires_full_review": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", required=True)
    parser.parse_args()
    lines = [
        {"ref": "D01:L1.1", "page": 1, "text": "放款条件："},
        {"ref": "D01:L1.2", "page": 1, "text": "1. 放款前须提供决议并办妥抵押登记，"},
        {"ref": "D01:L2.1", "page": 2, "text": "且经复核后方可提款。"},
    ]
    grouped = candidates(lines)
    assert len(grouped) == 1 and len(grouped[0]["refs"]) == 2
    assert validate_coverage(grouped, lines)["covered"]
    print(
        json.dumps(
            {
                "profile": "synthetic_candidate_grouping",
                "model_calls": 0,
                "candidates": grouped,
                "not_a_completeness_or_rule_verdict": True,
            },
            ensure_ascii=False,
        )
    )
