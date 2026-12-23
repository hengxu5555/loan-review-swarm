"""Conservative literal-text grounding example, independent of loanreview.

The host supplies immutable field specs and original numbered lines. This small
adapter supports text only; money/list/date semantics belong to a domain adapter.
"""

import re
import unicodedata


def _text(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def check(specs: dict, lines: dict, submission: dict) -> dict:
    def reject(code, hint):
        return {"ok": False, "code": code, "hint": hint}

    if set(submission) - {"key", "value", "refs", "note"}:
        return reject("E_INVALID", "只提交字段、值、引用和缺失说明")
    spec = specs.get(submission.get("key"))
    if not spec or "value" not in submission:
        return reject("E_INVALID", "先读取字段规格，不新增字段")
    refs = submission.get("refs", [])
    if not isinstance(refs, list) or any(not isinstance(ref, str) or ref not in lines for ref in refs):
        return reject("E_UNGROUNDED", "重新读取原文，使用服务端返回的行号")
    value = submission["value"]
    if value is None:
        if not isinstance(submission.get("note"), str) or not submission["note"].strip():
            return reject("E_INVALID", "缺失值必须明确说明，不猜测")
        return {"ok": True, "value": None, "refs": refs, "confidence": 0}
    if spec.get("type") != "text":
        return reject("E_UNSUPPORTED", "交领域适配器处理，通用示例只验证文本")
    if not isinstance(value, str) or not value.strip() or not refs:
        return reject("E_UNGROUNDED", "非空值必须引用含完整值的原文行")
    if len({lines[ref]["doc_id"] for ref in refs}) != 1:
        return reject("E_UNGROUNDED", "一次提交不得拼接不同单据")
    normalized = _text(value)
    pattern = re.escape(normalized)
    if normalized.isascii():
        pattern = r"(?<![A-Za-z0-9_-])" + pattern + r"(?![A-Za-z0-9_-])"
    if not any(re.search(pattern, _text(lines[ref]["text"])) for ref in refs):
        return reject("E_UNGROUNDED", "缩小到含完整值的原文行并更正值；不能改造原文")
    return {
        "ok": True,
        "value": normalized,
        "refs": refs,
        "confidence": min(lines[ref].get("confidence", 1) for ref in refs),
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", required=True)
    parser.parse_args()
    specs = {"number": {"type": "text"}}
    lines = {"D1:L1.1": {"doc_id": "D1", "page": 1, "text": "编号：SYN-001"}}
    assert not check(specs, lines, {"key": "number", "value": "SYN-002", "refs": ["D1:L1.1"]})["ok"]
    assert check(specs, lines, {"key": "number", "value": "SYN-001", "refs": ["D1:L1.1"]})["ok"]
    print("literal grounding reject/correct smoke passed; no model")
