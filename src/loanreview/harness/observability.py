"""Structural SDK observations; business text and credentials never enter traces."""

import hashlib
import json
import re
from typing import Any

from loanreview.harness.protocol import validate_message


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def protocol_metadata(text: str) -> dict[str, Any] | None:
    markers = {
        "P1": ("【任务】", ("目标：", "范围：", "依赖：", "验收：")),
        "P2": ("【结果】", ("案件",)),
        "P3": ("【补录请求】", ("案件", "单据", "字段", "原因：")),
        "P4": ("【补录完成】", ("案件", "单据", "字段", "结果：")),
        "P5": ("【待裁决】", ("案件", "证据：", "成员意见：")),
        "P6": ("我将按以下裁决记录", ("理由",)),
    }
    for kind, (marker, _required) in markers.items():
        if marker in text:
            return {"protocol": kind, "valid": validate_message(text, kind),
                    "message_id": digest(text), "p5_item_ids": sorted(set(re.findall(r"\bF[0-9a-f]{4,32}\b", text)))}
    return None


def tool_metadata(name: str, args: dict[str, Any]) -> dict[str, Any]:
    data: dict[str, Any] = {"tool_name": name, "args_sha": hashlib.sha256(
        json.dumps(args, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()}
    # Only structural IDs, never the values of submitted fields or annotations.
    for key in ("doc", "pages", "check_id", "check_ids", "task_id", "finding_id", "action"):
        if key in args:
            data["doc_id" if key == "doc" else key] = args[key]
    if isinstance(args.get("fields"), list):
        data["field_keys"] = [item.get("key") for item in args["fields"] if isinstance(item, dict)]
    if "comment" in args:
        data["comment_sha"] = digest(args["comment"])
        data["promote_to_policy"] = args.get("promote_to_policy", False)
    if "check_id" in data:
        data["check_ids"] = [data["check_id"]]
    return data


def result_metadata(result: Any) -> dict[str, Any]:
    if isinstance(result, dict) and "result" in result:
        result = result["result"]
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except ValueError:
            return {}
    if not isinstance(result, dict) or type(result.get("ok")) is not bool:
        return {}
    data = {"ok": result["ok"]}
    if not result["ok"] and isinstance(result.get("error"), dict):
        data["code"] = result["error"].get("code")
    body = result.get("data", {})
    if isinstance(body, dict):
        if isinstance(body.get("facts_hash"), str):
            data["facts_hash"] = body["facts_hash"]
        if isinstance(body.get("check_stamps"), dict):
            data["check_stamps"] = body["check_stamps"]
        if isinstance(body.get("accepted"), list) and isinstance(body.get("rejected"), list):
            data["submission_outcomes"] = [
                {"key": key, "accepted": True, "reason_code": ""} for key in body["accepted"]
            ] + [{"key": item.get("key"), "accepted": False, "reason_code": item.get("code", "E_INVALID")}
                 for item in body["rejected"] if isinstance(item, dict)]
    return data
