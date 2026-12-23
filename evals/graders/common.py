from __future__ import annotations

import math
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any

Metric = dict[str, Any]


def metric(
    value: float | int | bool | None,
    *,
    numerator: int | None = None,
    denominator: int | None = None,
    reason: str | None = None,
    details: Any = None,
) -> Metric:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("metric must be finite")
    result: Metric = {"value": value, "observed": value is not None}
    if numerator is not None:
        result["numerator"] = numerator
    if denominator is not None:
        result["denominator"] = denominator
    if value is None:
        result["reason"] = reason or "无可用观测"
    if details is not None:
        result["details"] = details
    return result


def ratio(hits: int, total: int, reason: str = "无适用样本") -> Metric:
    return metric(hits / total if total else None, numerator=hits, denominator=total, reason=reason)


def unobserved(names: list[str], reason: str) -> dict[str, Metric]:
    return {name: metric(None, reason=reason) for name in names}


def normalized(value: Any) -> Any:
    if isinstance(value, dict) and "value" in value:
        return normalized(value["value"])
    if isinstance(value, dict):
        return {key: normalized(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalized(item) for item in value]
    if isinstance(value, str):
        return "".join(unicodedata.normalize("NFKC", value).split())
    return value


def equal(actual: Any, expected: Any, kind: str = "text") -> bool:
    actual, expected = normalized(actual), normalized(expected)
    if kind in {"amount", "rate", "months"}:
        try:
            a, b = Decimal(str(actual)), Decimal(str(expected))
            return a.is_finite() and b.is_finite() and a == b
        except (InvalidOperation, ValueError, TypeError):
            return False
    # bool must not compare equal to integer 0/1 by accident.
    if isinstance(actual, bool) != isinstance(expected, bool):
        return False
    return bool(actual == expected)


def observations(events: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [dict(event.get("data", event)) for event in events if event.get("kind") == kind]
