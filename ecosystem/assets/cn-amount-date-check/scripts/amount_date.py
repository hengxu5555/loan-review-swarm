"""Standalone Decimal/calendar utilities. No IO, model, business approval, or bank policy."""

import calendar
import re
import unicodedata
from datetime import date
from decimal import Decimal

DIGITS = dict(zip("零壹贰叁肆伍陆柒捌玖", range(10), strict=True))
DIGITS.update(dict(zip("〇一二三四五六七八九", range(10), strict=True)))
DIGITS.update({"两": 2, "貳": 2, "參": 3, "陸": 6})
UNITS = {"十": 10, "拾": 10, "百": 100, "佰": 100, "千": 1000, "仟": 1000}


def _small(text: str) -> int:
    total, pending, previous = 0, None, 10000
    gap_marked = False
    for index, ch in enumerate(text):
        if ch in DIGITS:
            digit = DIGITS[ch]
            if pending not in (None, 0):
                raise ValueError("连续数字或缺少位权")
            pending = digit
            gap_marked = gap_marked or digit == 0
        elif ch in UNITS:
            unit = UNITS[ch]
            if unit >= previous or pending == 0:
                raise ValueError("位权必须递减")
            if pending is None and not (index == 0 and unit == 10):
                raise ValueError("位权前缺少数字")
            total += (1 if pending is None else pending) * unit
            previous, pending = unit, None
            gap_marked = False
        else:
            raise ValueError("无法识别的金额字符")
    if total and pending and previous >= 100 and not gap_marked:
        raise ValueError("缺少零位或单位，口语金额有歧义")
    return total + (pending or 0)


def _integer(text: str) -> int:
    text = text.replace("萬", "万").replace("億", "亿")
    if text.count("亿") > 1 or text.count("万") > 1:
        raise ValueError("暂不支持重复亿/万位权")
    if "亿" in text:
        left, right = text.split("亿")
        if not left or "万" in left:
            raise ValueError("支持零至九千九百九十九亿")
        tail = _integer(right) if right else 0
        if tail and tail < 10000000 and not right.startswith(("零", "〇")):
            raise ValueError("亿后的缺位须明确写零")
        return _small(left) * 100000000 + tail
    if "万" in text:
        left, right = text.split("万")
        if not left:
            raise ValueError("万前缺少数字")
        tail = _small(right) if right else 0
        if tail and tail < 1000 and not right.startswith(("零", "〇")):
            raise ValueError("万后的缺位须明确写零")
        return _small(left) * 10000 + tail
    return _small(text)


def parse_amount(value: str) -> Decimal:
    text = re.sub(r"[\s￥¥]", "", unicodedata.normalize("NFKC", value))
    text = text.removeprefix("人民币").replace("圆", "元")
    if re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?元?", text):
        return Decimal(text.removesuffix("元").replace(",", "")).quantize(Decimal(".01"))
    if not text or len(text) > 100:
        raise ValueError("金额为空或超出长度限制")
    if "整" in text or "正" in text:
        if not text.endswith(("元整", "元正")):
            raise ValueError("整/正仅用于无角分金额")
        text = text[:-1]
    if text.count("元") > 1:
        raise ValueError("重复元")
    integer, fraction = text.split("元") if "元" in text else ("", text)
    if not integer and not any(ch in text for ch in "角分"):
        integer, fraction = text, ""
    digit = "[" + "".join(DIGITS) + "]"
    if fraction and not re.fullmatch(rf"(?:零?{digit}角)?(?:零?{digit}分)?", fraction):
        raise ValueError("角分格式无效")
    if not integer and not fraction:
        raise ValueError("缺少金额")
    amount = Decimal(_integer(integer)) if integer else Decimal(0)
    for ch, unit in re.findall(rf"({digit})([角分])", fraction):
        amount += Decimal(DIGITS[ch]) / (10 if unit == "角" else 100)
    return amount.quantize(Decimal(".01"))


def amounts_match(numeric: str, uppercase: str) -> bool:
    return parse_amount(numeric) == parse_amount(uppercase)


def parse_date(value: str) -> date:
    text = unicodedata.normalize("NFKC", value).strip()
    match = re.fullmatch(r"(\d{4})[年/.-](\d{1,2})[月/.-](\d{1,2})日?", text)
    if match is None:
        raise ValueError("日期必须包含明确年月日")
    return date(*(int(x) for x in match.groups()))


def add_months(start: date, months: int) -> date:
    if type(months) is not int or not 0 <= months <= 1200:
        raise ValueError("月数须为0至1200整数")
    index = start.year * 12 + start.month - 1 + months
    year, month = divmod(index, 12)
    return date(year, month + 1, min(start.day, calendar.monthrange(year, month + 1)[1]))


def term_dates(start: str, end: str, months: int) -> dict:
    first, last = parse_date(start), parse_date(end)
    if last < first:
        raise ValueError("结束日期早于开始日期")
    expected = add_months(first, months)
    return {
        "expected_end": expected.isoformat(),
        "matches": expected == last,
        "elapsed_days": (last - first).days,
        "convention": "same_day_clamped_to_month_end",
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", required=True)
    parser.parse_args()
    assert amounts_match("123.05", "壹佰贰拾叁元零伍分")
    assert term_dates("2024-01-31", "2024-02-29", 1)["matches"]
    print("amount/date standalone smoke passed; no model or approval")
