"""Recursive JSON redaction without logging or inspecting the host environment."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

SENSITIVE_KEY = re.compile(r"key|token|secret|password|passwd|authorization|credential|cookie", re.IGNORECASE)
# Consume every nonempty token segment, including short first segments; leave
# a sentence-ending period outside the match. Reuse this in trajectory output.
SK_TOKEN_PATTERN = r"sk-[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*"
TOKEN_TEXT = re.compile(rf"(?i)\bbearer\s+[^\s,;\"']+|\b{SK_TOKEN_PATTERN}")
ASSIGNMENT = re.compile(
    r"(?i)((?:api[_-]?key|access[_-]?token|secret|password)\s*[=:]\s*)"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
URL_PASSWORD = re.compile(r"(https?://[^\s/:@]+:)[^\s/@]+(@)", re.IGNORECASE)


def redact(value: Any, secrets: Sequence[str] = (), *, replacement: str = "***") -> Any:
    """Preserve JSON structure, mask sensitive-key values and secrets in nested text.

    Callers supply known secrets; this function never reads environment values.
    Cycles/deep or unsupported objects are masked rather than stringified.
    """
    known = sorted({secret for secret in secrets if secret}, key=len, reverse=True)
    active: set[int] = set()

    def text(item: str) -> str:
        for secret in known:
            item = item.replace(secret, replacement)
        item = TOKEN_TEXT.sub(replacement, item)
        item = ASSIGNMENT.sub(lambda match: match[1] + replacement, item)
        return URL_PASSWORD.sub(lambda match: match[1] + replacement + match[2], item)

    def walk(item: Any, depth: int) -> Any:
        if depth > 32:
            return replacement
        if isinstance(item, str):
            return text(item)
        if item is None or isinstance(item, (bool, int, float)):
            return item
        if id(item) in active:
            return replacement
        if isinstance(item, (Mapping, list, tuple)):
            active.add(id(item))
            try:
                if isinstance(item, Mapping):
                    return {
                        text(str(key)): replacement if SENSITIVE_KEY.search(str(key)) else walk(child, depth + 1)
                        for key, child in item.items()
                    }
                values = [walk(child, depth + 1) for child in item]
                return tuple(values) if isinstance(item, tuple) else values
            finally:
                active.remove(id(item))
        return replacement

    return walk(value, 0)
