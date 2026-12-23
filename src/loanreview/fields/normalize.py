import re
import unicodedata
from decimal import Decimal

from loanreview.extraction.normalizers import cn_amount_to_decimal, normalize_date, normalize_org_name, term_to_months


def text(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def amount(value: str) -> Decimal:
    value = text(value).replace(",", "").replace("人民币", "").lstrip("¥￥")
    match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)万(?:元)?", value)
    if match:
        return (Decimal(match[1]) * 10000).quantize(Decimal(".01"))
    return cn_amount_to_decimal(value)


def normalize(value: object, kind: str) -> object:
    if value is None:
        return None
    if kind in {"text", "org"}:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("文本值不能为空")
        return normalize_org_name(value) if kind == "org" else unicodedata.normalize("NFKC", value).strip()
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError("必须提交JSON布尔值")
        return value
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError("数值或日期格式错误")
    if kind == "amount":
        return amount(str(value))
    if kind == "rate":
        result = Decimal(text(str(value)).rstrip("%"))
        if not result.is_finite():
            raise ValueError("利率必须是有限数值")
        return result
    if kind == "date":
        return normalize_date(str(value))
    if kind == "months":
        return term_to_months(text(str(value)))
    raise ValueError("不支持的字段类型")
