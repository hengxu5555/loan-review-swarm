"""Per-file work units inside one credentialled SwarmFlow docs node."""

from collections.abc import Awaitable, Callable
from typing import Any

from loanreview.docs.service import DocFieldService
from loanreview.rules import registry
from loanreview.schemas import CheckKind, Document

CONTRACTS = {"loan_contract", "guarantee_contract", "mortgage_contract", "trade_contract"}


def document_gaps(short: str, docs: dict, missing: dict, seals: set[str]) -> dict:
    gaps = {}
    for name, doc in docs.items():
        if name != short and doc.source_doc_id != docs[short].doc_id:
            continue
        needs = list(missing.get(name, []))
        if doc.doc_type in CONTRACTS and doc.doc_id not in seals:
            needs.append("seal_inspect")
        if needs:
            gaps[name] = needs
    return gaps


def documents(service: DocFieldService, case: str) -> dict[str, Document]:
    return {k: Document.model_validate_json(row.payload) for k, row in service.documents(case).items()}


def outstanding(service: DocFieldService, case: str, short: str) -> dict:
    seals = {v["doc_id"] for v in service._values(case)
             if v.get("grounding") == "image" and v["key"].startswith("seals.")}
    return document_gaps(short, documents(service, case), service.missing_required(case), seals)


def doc_prompt(case: str, short: str, pages: int, gaps: dict) -> str:
    return (
        f"【任务】docs 案件 {case}。你是 doc_clerk。宿主逐份分配，本次只处理 {short} 共 {pages} 页和它的附件。"
        "不要处理其他文件，不等待全案结束。只对本次文件报告是否完成。"
        f"\n当前未完成项 {gaps}。__classification__ 表示尚未分类。已分类时用 case_overview 和 fields_get 恢复，"
        "不得重复录入已受理值。逐页 doc_read，先 doc_classify 引用标题，分类成功后查 field_spec，"
        "逐项核对全部有证据的字段（含可选和零值），同单据合为一次 fields_submit。"
        "提交时 fields 必须是对象数组，每条含 key、value、refs，引用格式为单据短号:L页.行。"
        "原文确无必填项才可提交 null 并在 note 说明，不得用空值规避拒收。核对回执，按原因修正。"
        "合同必须 seal_inspect。不同类型附件须读完相邻页判断边界后一次登记全部原页码，"
        "再用新短号和原页码重读并引用。仅用真实工具保存，不能以总结代替。"
        f"\n每项需要 case_id 的工具填 {case}，需要 actor 的填 doc_clerk。只传工具声明的参数。"
        "所有工具参数必须是严格 JSON。最后仅返回本文件的步骤结果，task_id 固定 docs，summary 简短。"
    )


async def run_documents(
    case: str, physical: dict[str, int], gaps: Callable[[str], dict],
    execute: Callable[[str, str, int], Awaitable[dict]],
) -> dict[str, Any]:
    if not physical:
        raise ValueError("没有物理材料")
    summaries = []
    for short, pages in physical.items():
        for attempt in (1, 2):
            remaining = gaps(short)
            if not remaining:
                break
            value = await execute(short, doc_prompt(case, short, pages, remaining), attempt)
            if value.get("task_id") != "docs":
                raise ValueError("录入节点返回了其他任务")
            if value.get("status", "completed") == "completed" and not gaps(short):
                summaries.append(str(value.get("summary", ""))[:160])
                break
            if attempt == 2 or not gaps(short):
                raise ValueError(f"{short} 仍有待核验的材料或字段")
    if any(gaps(short) for short in physical):
        raise ValueError("前序材料发生变化，需重新核对")
    return {"task_id": "docs", "status": "completed", "summary": "\n".join(summaries)}


def reusable_checks(label: str, checks: dict[str, str], stale: list[str]) -> list[str]:
    owned = [cid for cid, task in checks.items() if task == label]
    return [] if set(owned).intersection(stale) else owned


def task_hint(label: str, checks: dict[str, str]) -> str:
    if label == "pending":
        return ("先调用 report_draft 生成真实草稿与人工队列。只列当前待人工和已升级且仍未裁决的结论短号，"
                "用 findings_list 核实大小写。不得自行裁决或定稿。")
    owned = [key for key, owner in checks.items() if owner == label]
    deterministic = [cid for cid in owned if registry.all_specs()[cid].kind == CheckKind.DETERMINISTIC]
    semantic = [cid for cid in owned if cid not in deterministic]
    parts = []
    if label == "cond":
        parts.append("先读取 conditions_candidates 与批复原页，完整拆解，必须取得 conditions_submit 成功回执。")
    if deterministic:
        parts.append("checks_run 一次传 check_ids 列表 " + ", ".join(deterministic) + "。")
    if semantic:
        parts.append("以下各项必须单独逐次调用 semantic_judge，不能放入 checks_run：" + ", ".join(semantic) + "。")
    if owned:
        parts.append(f"JSON 的 task_id 必须精确填写 {label}。全部本职检查已保存且异常已说明时，"
                     "status 用 completed。遗留人工核验项列入 open_findings，交由主审核对，不推断通过。")
        parts.append("检查每条工具回执，异常时追溯证据并按职责写明说明或升级，不能代替人审。")
    return "".join(parts)
