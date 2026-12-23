"""Deterministic field normalization; never approximate an organization name."""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

_DIGITS = {ch: i for i, ch in enumerate("零壹贰叁肆伍陆柒捌玖")}
_DIGITS.update({ch: i for i, ch in enumerate("〇一二三四五六七八九")})
_DIGITS.update({"两": 2, "貳": 2, "參": 3, "陸": 6})
_UNITS = {
    "十": 10,
    "拾": 10,
    "百": 100,
    "佰": 100,
    "千": 1000,
    "仟": 1000,
    "万": 10000,
    "萬": 10000,
    "亿": 100000000,
    "億": 100000000,
}


def normalize_org_name(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).strip()


def normalize_account(value: str) -> str:
    return re.sub(r"[\s-]+", "", unicodedata.normalize("NFKC", value))


def _cn_integer(value: str) -> int:
    total = section = number = 0
    for ch in value:
        if ch in _DIGITS:
            number = _DIGITS[ch]
        elif ch in _UNITS:
            unit = _UNITS[ch]
            if unit < 10000:
                section += (number or 1) * unit
            elif unit == 100000000:
                total = (total + section + number) * unit
                section = 0
            else:
                total += (section + number) * unit
                section = 0
            number = 0
        else:
            raise ValueError(f"unsupported Chinese number character: {ch}")
    return total + section + number


def cn_amount_to_decimal(value: str) -> Decimal:
    text = unicodedata.normalize("NFKC", value)
    text = re.sub(r"[\s,，￥¥]", "", text).replace("人民币", "").replace("圆", "元")
    try:
        amount = Decimal(text.removesuffix("元")).quantize(Decimal("0.01"))
        if not amount.is_finite():
            raise ValueError("amount must be finite")
        return amount
    except InvalidOperation:
        pass
    if not text:
        raise ValueError("amount is empty")
    text = text.replace("整", "").replace("正", "")
    integer, fraction = text.split("元", 1) if "元" in text else ("", text)
    if not integer and not any(ch in text for ch in "角分"):
        integer, fraction = text, ""
    amount = Decimal(_cn_integer(integer)) if integer else Decimal(0)
    for unit, denominator in (("角", 10), ("分", 100)):
        match = re.search(r"([零壹贰叁肆伍陆柒捌玖〇一二三四五六七八九两貳參陸])" + unit, fraction)
        if match:
            amount += Decimal(_DIGITS[match[1]]) / denominator
    if fraction and not re.fullmatch(r"[零壹贰叁肆伍陆柒捌玖〇一二三四五六七八九两貳參陸角分]*", fraction):
        raise ValueError(f"invalid Chinese amount: {value}")
    return amount.quantize(Decimal("0.01"))


def normalize_date(value: str) -> date:
    text = unicodedata.normalize("NFKC", value).strip()
    # OCR separates numeric words from Chinese date units. Only remove spaces
    # adjacent to date separators; never join a broken year/day digit sequence.
    text = re.sub(r"\s*([年/月.日-])\s*", r"\1", text)
    match = re.fullmatch(r"(\d{4})[年/.-](\d{1,2})[月/.-](\d{1,2})日?", text)
    if not match:
        raise ValueError(f"invalid date: {value}")
    return date(*(int(part) for part in match.groups()))


def term_to_months(value: str) -> int:
    text = value.strip().replace("个月", "月")
    multiplier = 12 if text.endswith("年") else 1
    number = text.removesuffix("年").removesuffix("月")
    return (int(number) if number.isdigit() else _cn_integer(number)) * multiplier
