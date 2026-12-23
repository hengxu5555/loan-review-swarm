"""Shared format validation; only structural booleans leave the runtime."""

import re

PATTERNS = {
    "P1": r"【任务】\S+\s+案件\s+\S+[\s\S]*目标：[\s\S]*范围：[\s\S]*依赖：[\s\S]*验收：[\s\S]*完成方式：",
    "P2": (r"【结果】\S+\s+案件\s+\S+[\s\S]*(?:检查项：[\s\S]*主要问题：[\s\S]*已升级人工："
           r"[\s\S]*疑似录入错误：|单据：[\s\S]*字段：[\s\S]*签章检查：[\s\S]*需关注：)"),
    "P3": r"【补录请求】案件\s+\S+\s+单据\s+\S+\s+字段\s+\S+[\s\S]*原因：\S",
    "P4": r"【补录完成】案件\s+\S+\s+单据\s+\S+\s+字段\s+\S+[\s\S]*结果：\S",
    "P5": r"【待裁决】案件\s+\S+[，,]\s*共\s*\d+\s*项[\s\S]*请逐项回复[\s\S]*问题：[\s\S]*证据：[\s\S]*成员意见：",
    "P6": r"我将按以下裁决记录[\s\S]*F\w+\s*→[\s\S]*理由：",
}


def validate_message(text: str, kind: str) -> bool:
    if kind not in PATTERNS or not re.search(PATTERNS[kind], text):
        return False
    if kind == "P5":
        count = re.search(r"共\s*(\d+)\s*项", text)
        items = re.findall(r"(?m)^\s*\d+[.、]\s*F\w+\s*[｜|]\s*C-[A-Z]+-\d{3}", text)
        return bool(count and len(items) == int(count.group(1)))
    return True

