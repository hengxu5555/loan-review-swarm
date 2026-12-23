"""TL-R9: bounded, actionable tool results without exposing tracebacks."""

import json
from typing import Any


class AgentToolError(ValueError):
    def __init__(self, code: str, message: str, hint: str, details: Any = None):
        super().__init__(message)
        self.code, self.message, self.hint, self.details = code, message, hint, details


def canonical_args(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def error(code: str, message: str, hint: str, details: Any = None) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": False, "error": {"code": code, "message": message[:1000], "hint": hint[:1500]}}
    if details is not None:
        result["error"]["details"] = details
    if len(canonical_args(result)) > 6000:
        result["error"].pop("details", None)
    return result


def success(data: Any) -> dict[str, Any]:
    result = {"ok": True, "data": data}
    if len(canonical_args(result)) > 6000:
        return error("E_LIMIT", "结果超过6000字符", "请缩小字段/单据范围，或使用offset/limit逐页读取。")
    return result


def page(items: list[Any], offset: int = 0, limit: int = 50, *, key: str = "items") -> dict[str, Any]:
    if offset < 0 or not 1 <= limit <= 50:
        raise AgentToolError("E_LIMIT", "分页参数超出范围", "offset应不小于0，limit应为1至50。")
    chosen: list[Any] = []
    for item in items[offset:offset + limit]:
        if len(canonical_args({key: [*chosen, item]})) > 4500:
            break
        chosen.append(item)
    if not chosen and offset < len(items):
        raise AgentToolError("E_LIMIT", "单条记录超过分页上限", "请指定更少的字段或查看原文引用。")
    end = offset + len(chosen)
    return {key: chosen, "total": len(items), "next": end if end < len(items) else None}
