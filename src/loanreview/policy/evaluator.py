"""Pure, typed DSL evaluation with correlated wildcard bindings."""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel

from loanreview.schemas import CaseFacts, Fact, PolicyWhen, Predicate

from .paths import allowed_paths

Binding = dict[str, int]


def validate_regex(pattern: str) -> None:
    # A deliberately small safe subset: no groups, alternation, backreferences,
    # or multiple repetitions. It covers ordinary invoice/name patterns.
    if len(pattern) > 100 or any(c in pattern for c in "()|") or re.search(r"\\[1-9]", pattern):
        raise ValueError("regex outside supported safe subset")
    repetitions = re.findall(r"(?<!\\)[*+?]|\{\d+(?:,\d*)?\}", pattern)
    if len(repetitions) > 1:
        raise ValueError("multiple or nested regex repetitions are forbidden")
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ValueError("invalid regex") from exc


def _resolve(ctx: CaseFacts, path: str) -> list[tuple[Any, Binding]]:
    values: list[tuple[Any, Binding]] = [(ctx, {})]
    prefix = ""
    for part in path.split("."):
        wildcard = part.endswith("[*]")
        key = part[:-3] if wildcard else part
        prefix = f"{prefix}.{part}" if prefix else part
        next_values: list[tuple[Any, Binding]] = []
        for obj, bindings in values:
            value = (
                getattr(obj, key, None)
                if isinstance(obj, BaseModel)
                else obj.get(key)
                if isinstance(obj, dict)
                else None
            )
            if wildcard and isinstance(value, list):
                next_values.extend((entry, {**bindings, prefix: index}) for index, entry in enumerate(value))
            elif not wildcard:
                next_values.append((value, bindings))
        values = next_values
    return values


def _convert(actual: Any, expected: Any) -> Any:
    if isinstance(actual, Decimal):
        return Decimal(str(expected))
    if isinstance(actual, date):
        return date.fromisoformat(str(expected))
    if isinstance(actual, bool):
        if not isinstance(expected, bool):
            raise ValueError("boolean values require a JSON boolean")
        return expected
    if isinstance(actual, int):
        if isinstance(expected, bool) or Decimal(str(expected)) != int(Decimal(str(expected))):
            raise ValueError("integer comparison requires an integer")
        return int(expected)
    if isinstance(actual, str):
        if not isinstance(expected, str):
            raise ValueError("string comparison requires a string")
        return unicodedata.normalize("NFKC", expected)
    return expected


def _matches(actual: Any, predicate: Predicate) -> bool:
    op, value = predicate.op, predicate.value
    if op == "not_exists":
        return actual is None
    if op == "exists":
        return actual is not None
    if actual is None:
        return False
    if isinstance(actual, str):
        actual = unicodedata.normalize("NFKC", actual)
    try:
        if op in {"in", "not_in", "contains_any", "between"}:
            if not isinstance(value, list):
                return False
            values = [_convert(actual, v) for v in value]
            if op == "in":
                return actual in values
            if op == "not_in":
                return actual not in values
            if op == "contains_any":
                return isinstance(actual, str) and any(v in actual for v in values)
            return len(values) == 2 and bool(values[0] <= actual <= values[1])
        if op == "regex":
            if not isinstance(actual, str) or not isinstance(value, str) or len(actual) > 2000:
                return False
            validate_regex(value)
            return re.fullmatch(value, actual) is not None
        expected = _convert(actual, value)
        if op == "eq":
            return bool(actual == expected)
        if op == "ne":
            return bool(actual != expected)
        if op == "contains":
            return isinstance(actual, str) and expected in actual
        if op == "lte":
            return bool(actual <= expected)
        if op == "gte":
            return bool(actual >= expected)
    except (ValueError, TypeError, InvalidOperation, OverflowError):
        return False
    return False


def _join(left: list[Binding], right: list[Binding]) -> list[Binding]:
    return [{**a, **b} for a in left for b in right if all(k not in b or b[k] == v for k, v in a.items())]


def evaluate(when: PolicyWhen, ctx: CaseFacts, *, require_reliable_facts: bool = False) -> bool:
    def matches(predicate: Predicate) -> list[Binding]:
        if predicate.path not in allowed_paths():
            return []
        values = _resolve(ctx, predicate.path)
        if require_reliable_facts and predicate.path.endswith(".value"):
            reliable_bindings = [
                binding
                for fact, binding in _resolve(ctx, predicate.path[:-6])
                if isinstance(fact, Fact) and fact.present and fact.confidence >= 0.85 and fact.evidence is not None
            ]
            values = [(value, binding) for value, binding in values if binding in reliable_bindings]
        return [binding for value, binding in values if _matches(value, predicate)]

    bindings: list[Binding] = [{}]
    for predicate in when.all:
        bindings = _join(bindings, matches(predicate))
        if not bindings:
            return False
    if when.any:
        return any(_join(bindings, matches(predicate)) for predicate in when.any)
    return bool(bindings)
