from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import InvalidOperation

from loanreview.docs.lines import Line
from loanreview.extraction.normalizers import _cn_integer, normalize_date, term_to_months

from .normalize import amount, normalize, text
from .spec import FieldSpec

NUMBER = r"(?<![A-Za-z0-9_.-])[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:万(?:元)?|元)?(?![A-Za-z0-9_.])"
CHINESE = (
    r"(?<![0-9.零壹贰叁肆伍陆柒捌玖拾佰仟万萬亿億貳參陸])"
    r"[零壹贰叁肆伍陆柒捌玖拾佰仟万萬亿億貳參陸]+(?:元|圆)[零壹贰叁肆伍陆柒捌玖角分整正]*"
)
DATE = r"\d{4}\s*[年/.-]\s*\d{1,2}\s*[月/.-]\s*\d{1,2}\s*日?"


@dataclass
class GroundingResult:
    accepted: bool
    value: object = None
    code: str = ""
    reason: str = ""
    hint: str = "请引用真正包含完整字段值的原文行"
    grounding: str = "strong"
    confidence: float = 1


def check(spec: FieldSpec, value: object, cited: list[Line], note: str = "") -> GroundingResult:
    if value is None:
        return (
            GroundingResult(True, confidence=0)
            if note.strip()
            else GroundingResult(False, code="E_INVALID", reason="null必须说明原文缺失原因")
        )
    if not cited:
        return GroundingResult(False, code="E_UNGROUNDED", reason="非空值必须引用原文")
    confidence = min(line.confidence for line in cited)
    if spec.type == "list":
        if not isinstance(value, list) or not 1 <= len(value) <= 200:
            return GroundingResult(False, code="E_INVALID", reason="明细必须是1至200项列表")
        items = []
        for item in value:
            if (
                not isinstance(item, dict)
                or set(item) - {"name", "amount_with_tax", "refs"}
                or not {"name", "amount_with_tax"} <= set(item)
            ):
                return GroundingResult(False, code="E_INVALID", reason="每项明细仅允许name/amount_with_tax/refs")
            refs = item.get("refs")
            selected = [line for line in cited if line.ref in refs] if isinstance(refs, list) else cited
            name_spec = FieldSpec(key="name", label="品名", type="text", required=True, hints=[])
            amount_spec = FieldSpec(key="amount_with_tax", label="含税金额", type="amount", required=True, hints=[])
            matches = [line for line in selected if check(name_spec, item["name"], [line]).accepted]
            pair = None
            for name_line in matches:
                for money_line in selected:
                    same_row = money_line.ref == name_line.ref
                    label = re.match(r"^([^:：|]{1,30})[:：]", name_line.text.strip())
                    money_label = re.match(r"^([^:：|]{1,50})[:：]", money_line.text.strip())
                    linked = (
                        label is not None
                        and money_label is not None
                        and money_line.page == name_line.page
                        and money_line.number == name_line.number + 1
                        and 0 <= money_line.bbox.y0 - name_line.bbox.y1 <= 40
                        and text(money_label[1])
                        in {text(label[1]) + suffix for suffix in ("含税金额", "金额", "价税合计")}
                    )
                    if same_row or linked:
                        money = check(amount_spec, item["amount_with_tax"], [money_line])
                        if money.accepted:
                            pair = name_line, money_line, money
                            break
                if pair:
                    break
            if pair is None:
                return GroundingResult(False, code="E_UNGROUNDED", reason="明细品名和金额必须由该项引用行共同佐证")
            name_line, money_line, money = pair
            items.append(
                {
                    "name": normalize(item["name"], "text"),
                    "amount_with_tax": str(money.value),
                    "refs": list(dict.fromkeys([name_line.ref, money_line.ref])),
                }
            )
        return GroundingResult(True, items, confidence=confidence)
    try:
        canonical = normalize(value, spec.type)
        joined = unicodedata.normalize("NFKC", "\n".join(line.text for line in cited))
        if spec.type in {"text", "org"}:
            supported = text(str(canonical)) in text(joined)
        elif spec.type == "bool":
            return GroundingResult(True, canonical, grounding="weak", confidence=min(confidence, 0.5))
        elif spec.type == "amount":
            # A date, certificate number or contract identifier is not a monetary token.
            monetary = re.sub(DATE, "", joined)
            uppercase = {amount(token) for token in re.findall(CHINESE, monetary)}
            numeric = {amount(token) for token in re.findall(NUMBER, monetary)}
            if uppercase:
                if len(uppercase) != 1:
                    return GroundingResult(
                        False, code="E_CONFLICT", reason="引用内有多个不同大写金额，请缩小到本字段原文"
                    )
                primary = next(iter(uppercase))
                if canonical != primary:
                    return GroundingResult(False, code="E_UNGROUNDED", reason="大写金额优先，不能按冲突的小写金额提交")
                if numeric - uppercase and not note.strip():
                    return GroundingResult(False, code="E_CONFLICT", reason="大小写金额冲突，须按大写提交并在note说明")
                supported = True
            else:
                supported = canonical in numeric
        elif spec.type == "rate":
            tokens = re.findall(r"([0-9]+(?:\.[0-9]+)?)\s*[%％]", joined)
            tokens += [str(_cn_integer(token)) for token in re.findall(r"百分之([一二三四五六七八九十]+)", joined)]
            if not tokens and "利率" in joined:
                tokens = re.findall(r"(?<![0-9.])[0-9]+(?:\.[0-9]+)?(?![0-9.])", joined)
            supported = any(normalize(token, "rate") == canonical for token in tokens)
        elif spec.type == "date":
            supported = any(normalize_date(token) == canonical for token in re.findall(DATE, joined))
        else:
            terms = re.findall(r"[0-9一二三四五六七八九十百两]+(?:个月|月|年)", joined)
            supported = any(term_to_months(token) == canonical for token in terms)
            if "月数" in joined:
                supported |= any(int(token) == canonical for token in re.findall(r"\b[0-9]+\b", joined))
            dates = [normalize_date(token) for token in re.findall(DATE, joined)]
            if len(dates) == 2 and dates[0].day == dates[1].day:
                supported |= ((dates[1].year - dates[0].year) * 12 + dates[1].month - dates[0].month) == canonical
        if supported:
            return GroundingResult(True, canonical, confidence=confidence)
    except (ValueError, InvalidOperation, OverflowError):
        return GroundingResult(False, code="E_INVALID", reason="字段值或原文格式无法安全归一化")
    return GroundingResult(False, code="E_UNGROUNDED", reason="提交值无法由引用原文推出")
