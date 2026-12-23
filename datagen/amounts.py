"""Chinese uppercase amounts for synthetic PDF rendering."""

from decimal import Decimal

_DIGITS = "零壹贰叁肆伍陆柒捌玖"


def _section(number: int) -> str:
    result = ""
    pending_zero = False
    for value, unit in ((1000, "仟"), (100, "佰"), (10, "拾"), (1, "")):
        digit, number = divmod(number, value)
        if digit:
            if pending_zero and result:
                result += "零"
            result += _DIGITS[digit] + unit
            pending_zero = False
        else:
            pending_zero = True
    return result


def uppercase_money(raw: str) -> str:
    amount = Decimal(raw).quantize(Decimal("0.01"))
    if not 0 <= amount < Decimal("1000000000000"):
        raise ValueError("synthetic amount must be nonnegative and below one trillion")
    integer = int(amount)
    groups = []
    while integer:
        integer, section = divmod(integer, 10000)
        groups.append(section)
    result = ""
    previous_zero = False
    for index in range(len(groups) - 1, -1, -1):
        section = groups[index]
        if section:
            if result and (previous_zero or section < 1000):
                result += "零"
            result += _section(section) + ("", "万", "亿")[index]
            previous_zero = False
        else:
            previous_zero = True
    result = (result or "零") + "元"
    cents = int((amount - int(amount)) * 100)
    jiao, fen = divmod(cents, 10)
    if not cents:
        return result + "整"
    if jiao:
        result += _DIGITS[jiao] + "角"
    elif fen:
        result += "零"
    if fen:
        result += _DIGITS[fen] + "分"
    return result
