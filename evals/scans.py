"""FIN-T28: actual VLM transcription of the 57 public synthetic scanned pages.

The host manifest selects pages; no labels or pre-extracted fields enter OCR.
Render-log text is read only by the scorer. This is not a field-submission or
business-verdict benchmark; those independent metrics remain unobserved here.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlmodel import Session

from evals.artifacts import load_json, require_development_path
from evals.graders.common import normalized
from loanreview.harness.settings import Settings


def scan_inventory(data_root: Path) -> list[dict[str, Any]]:
    root = require_development_path(data_root)
    pages = []
    for split, total in (("dev", 20), ("evolution", 6)):
        for index in range(1, total + 1):
            case_id = f"{split}-{index:03d}"
            folder = root / split / case_id
            manifest = load_json(folder / "manifest.json")
            for item in manifest["files"]:
                if Path(item["file"]).name != item["file"]:
                    raise ValueError("扫描页索引文件越界")
                source = require_development_path(folder / "docs" / item["file"])
                actual = hashlib.sha256(source.read_bytes()).hexdigest()
                if actual != item["sha256"]:
                    raise ValueError("扫描材料与索引摘要不同")
                for page in item.get("scanned_pages", []):
                    if type(page) is not int or not 1 <= page <= item["pages"]:
                        raise ValueError("扫描索引页码无效")
                    pages.append(
                        {"split": split, "case_id": case_id, "file": item["file"], "page": page, "sha256": actual}
                    )
    if len(pages) != 57 or len({(p["case_id"], p["file"], p["page"]) for p in pages}) != 57:
        raise ValueError("FIN-T28固定开发材料应为57个唯一扫描页，不静默改变分母")
    return pages


def score_transcription(lines: list[str] | None, expected: list[str]) -> dict[str, Any]:
    truth = set(normalized(line) for line in expected if line.strip())
    if lines is None:
        return {"line_hits": None, "expected_lines": len(truth), "line_recall": None}
    text = normalized(" ".join(lines))
    hits = sum(line in text for line in truth)
    return {"line_hits": hits, "expected_lines": len(truth), "line_recall": hits / len(truth) if truth else None}


def _expected(folder: Path, file: str, page: int) -> list[str]:
    log = load_json(folder / "render_log.json").get(file, {})
    return [
        entry["line_text"]
        for records in log.values()
        for entry in records
        if entry.get("page") == page and entry.get("kind") != "visual_truth" and entry.get("line_text")
    ]


def _transcribe(data_root: Path, pages: list[dict[str, Any]], target: Path, settings: Settings) -> list[dict[str, Any]]:
    from evals.context import load_context
    from evals.run import repository_for
    from loanreview.docs.service import DocFieldService
    from loanreview.store.agent_store import begin_agent_run, finish_agent_run, open_agent_case
    from loanreview.store.models import RunRow

    rows = []
    for case_id in dict.fromkeys(page["case_id"] for page in pages):
        selected = [page for page in pages if page["case_id"] == case_id]
        source = data_root / selected[0]["split"] / case_id
        context, context_hash = load_context(source)
        home = target / case_id
        repo = repository_for(home, data_root, settings=settings, context=context)
        run = None
        try:
            cid = open_agent_case(repo, source)
            run = begin_agent_run(repo, cid)
            service = DocFieldService(repo)
            files = {Path(row.path).name: key for key, row in service.documents(cid).items()}
            started = time.monotonic()
            stopped = False
            for page in selected:
                row = {
                    **page,
                    "status": "not_run",
                    "context_sha256": context_hash,
                    "tokens_in": None,
                    "tokens_out": None,
                    "line_count": None,
                }
                if stopped or time.monotonic() - started >= settings.case_timeout_s:
                    row["reason"] = "本案预算/时限或先前用量真实性检查已停止；未再调用"
                    stopped = True
                    rows.append(row)
                    continue
                before = (0, 0)
                try:
                    with Session(repo.engine) as session:
                        current = session.get(RunRow, run.run_id)
                        if current is None:
                            raise ValueError("原OCR账本已丢失")
                        before = (current.tokens_in, current.tokens_out)
                        if current.status != "running":
                            raise ValueError("原OCR运行已停止")
                    # DocFieldService captures original run_id and uses the same
                    # durable judge/VLM budget callback as production tools.
                    lines = service.lines(cid, files[page["file"]], page["page"])
                    if not lines or any(line.source != "ocr" for line in lines):
                        raise ValueError("扫描页未返回真实OCR原文")
                    row.update(status="transcribed", line_count=len(lines))
                    transcript = home / f"{page['file']}-p{page['page']}.json"
                    transcript.write_text(
                        json.dumps([line.model_dump(mode="json") for line in lines], ensure_ascii=False, indent=2)
                        + "\n"
                    )
                    row["transcript_sha256"] = hashlib.sha256(transcript.read_bytes()).hexdigest()
                    row["transcript"] = str(transcript)
                    row.update(
                        score_transcription(
                            [line.text for line in lines], _expected(source, page["file"], page["page"])
                        )
                    )
                except Exception:
                    row.update(status="unknown", reason="OCR失败/来源不匹配/用量不可核实，保留人工核验")
                    row.update(score_transcription(None, _expected(source, page["file"], page["page"])))
                finally:
                    with Session(repo.engine) as session:
                        current = session.get(RunRow, run.run_id)
                        if current is None:
                            row.update(status="unknown", reason="原OCR运行账本丢失，不再调用")
                            stopped = True
                        else:
                            row.update(
                                tokens_in=current.tokens_in - before[0], tokens_out=current.tokens_out - before[1]
                            )
                            stopped = (
                                stopped
                                or current.status != "running"
                                or current.tokens_in + current.tokens_out >= settings.token_budget
                            )
                rows.append(row)
        finally:
            if run is not None:
                # OCR-only is deliberately not a completed loan review. This
                # closes/revokes the capability without fabricating a report.
                finish_agent_run(repo, run.run_id, error="转写专用评测结束；未执行业务审核或定稿")
            repo.engine.dispose()
    return rows


def evaluate_scans(
    *,
    data_root: Path = Path("data/v2"),
    out_dir: Path = Path("var/evaluation-20261209"),
    settings: Settings | None = None,
    execute_models: bool = False,
) -> tuple[Path, dict[str, Any]]:
    pages = scan_inventory(data_root)
    target = require_development_path(out_dir) / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ-scans")
    target.mkdir(parents=True, exist_ok=False)
    available = bool(
        execute_models
        and settings
        and settings.tool_models_enabled
        and settings.vlm
        and settings.ocr_backend == "vlm"
        and settings.vlm.api_key.get_secret_value().strip()
    )
    if available:
        assert settings is not None
        rows = _transcribe(data_root, pages, target, settings)
    else:
        rows = [
            {
                **page,
                "status": "not_run",
                "reason": "未显式授权或VLM配置缺失",
                "line_recall": None,
                "tokens_in": None,
                "tokens_out": None,
            }
            for page in pages
        ]
    successes = sum(row["status"] == "transcribed" for row in rows) if available else None
    known = [row for row in rows if row.get("line_hits") is not None]
    total_labels = sum(row["expected_lines"] for row in known)
    report = {
        "schema": "loanreview-scans-v1",
        "execution": (
            "actual_vlm"
            if any((row.get("tokens_in") or 0) + (row.get("tokens_out") or 0) > 0 for row in rows)
            else "attempted_failed"
            if available
            else "not_run"
        ),
        "model": settings.vlm.model if settings and settings.vlm else None,
        "summary": {
            "pages_total": 57,
            "pages_successful": successes,
            "pages_unknown": 57 - successes if successes is not None else None,
            "transcription_success_rate": successes / 57 if successes is not None else None,
            "observed_line_recall": sum(row["line_hits"] for row in known) / total_labels if total_labels else None,
            "field_acceptance_rate": None,
            "field_acceptance_reason": "此入口只转写；须由真实doc_clerk fields_submit审计独立衡量",
        },
        "pages": rows,
        "limitations": [
            "合成扫描57页，非真实银行扫描质量；render_log只用于事后原文行召回评分。",
            "OCR专用run在finally以未执行业务审核关闭，不计全案成功或人工减少。",
            "未取得转写的页保持未知；字段受理率不从真值或文本命中捏造。",
        ],
        "gate": {
            "passed": successes == 57,
            "failures": [],
            "unobserved": [] if successes == 57 else ["57页转写尚未全部取得可信结果"],
        },
    }
    path = target / "report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    return path, report
