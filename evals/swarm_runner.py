"""Opt-in, development-only model-backed evaluation with an isolated MCP server."""

from __future__ import annotations

import argparse
import asyncio
import json
import socket
import statistics
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from typing import Any

import uvicorn
from sqlmodel import Session

from loanreview.config import Settings
from loanreview.ingest.loader import load_case_bundle
from loanreview.mcp_server.server import create_server
from loanreview.rules.registry import all_specs
from loanreview.schemas.facts import InvoiceRegistryEntry
from loanreview.schemas.report import GroundTruth, derive_verdict
from loanreview.store.models import InvoiceRow, RunRow
from loanreview.store.repository import Repository
from loanreview.swarm.runner import RUNS, close_case, execute_swarm, is_available

from .metrics import case_metrics, summarize
from .runner import _provenance, score_extraction


@asynccontextmanager
async def local_mcp(repo: Repository) -> AsyncIterator[None]:
    """A fresh loopback endpoint routes evaluation grants to this database only."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    app = create_server(repo, dynamic=True).http_app(path="/mcp/")
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    repo.settings.mcp_url = f"http://127.0.0.1:{port}/mcp/"
    try:
        for _ in range(1000):
            if server.started:
                break
            if task.done():
                task.result()
                raise RuntimeError("评测MCP服务未能启动")
            await asyncio.sleep(0.01)
        else:
            raise TimeoutError("评测MCP服务启动超时")
        yield
    finally:
        server.should_exit = True
        try:
            await asyncio.wait_for(task, timeout=10)
        except TimeoutError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        finally:
            sock.close()


async def run(
    settings: Settings, *, split: str = "dev", data_dir: str | Path = "data",
    output_dir: str | Path = "evals/reports", case_ids: tuple[str, ...] | None = ("dev-001",),
) -> tuple[Path, dict[str, Any]]:
    if split != "dev":
        raise ValueError("蜂群调试评测只允许dev，test保持封存")
    if not is_available(settings):
        raise ValueError("真实蜂群评测需要SWARM_ENABLED及完整模型配置；不能将本地回退标为蜂群实测")
    roots = sorted(path for path in (Path(data_dir) / "dev").iterdir()
                   if path.is_dir() and (path / "docs").is_dir() and (case_ids is None or path.name in case_ids))
    if not roots or (case_ids is not None and {root.name for root in roots} != set(case_ids)):
        raise ValueError("所选dev样本不存在或没有材料")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    runtime = (settings.var_dir / "swarm_evaluations" / stamp).resolve()
    runtime.mkdir(parents=True, mode=0o700)
    config = settings.model_copy(update={
        "db_url": f"sqlite:///{runtime / 'evaluation.db'}", "var_dir": runtime,
        "entrusted_payment_threshold": Decimal("500000.00"),
    })
    repo = Repository(config)
    cases: list[dict[str, Any]] = []
    async with local_mcp(repo):
        for root in roots:
            started = perf_counter()
            bundle = load_case_bundle(root)
            fixture = json.loads((root / "evaluation_context.json").read_text())
            prior = [InvoiceRegistryEntry.model_validate(item) for item in fixture["invoice_registry"]]
            # import_case/begin_run rebuild the registry from persisted trusted
            # history, so load this scenario context before importing materials.
            if prior:
                with Session(repo.engine) as session:
                    for item in prior:
                        session.merge(InvoiceRow(invoice_no=item.invoice_no, case_id=item.case_id,
                                                 amount=str(item.amount_with_tax)))
                    session.commit()
            repo.import_case(bundle, root.resolve())
            row = repo.begin_run(bundle.facts.case_id, "swarm")
            try:
                await execute_swarm(repo, row)
            finally:
                live = RUNS.get(row.case_id)
                if live is not None and live.repo.engine.url == repo.engine.url:
                    await close_case(row.case_id)
            elapsed = perf_counter() - started
            with Session(repo.engine) as session:
                saved = session.get(RunRow, row.run_id)
                if saved is None:
                    raise RuntimeError("评测运行记录丢失")
                mode, status = saved.mode, saved.status
                tokens_in, tokens_out = saved.tokens_in, saved.tokens_out
            findings = repo.findings(row.case_id)
            # Answers are read only after the model-backed run has ended.
            classification, extraction = score_extraction(bundle, root)
            truth = GroundTruth.model_validate_json((root / "ground_truth.json").read_text())
            checks = case_metrics(truth, findings, all_specs(), bundle.documents, derive_verdict(findings, all_specs()))
            cases.append({
                "case_id": row.case_id, "requested_mode": "swarm", "effective_mode": mode, "run_status": status,
                "fallback": mode != "swarm", "swarm_completed": mode == "swarm" and status == "completed",
                "tokens_in": tokens_in, "tokens_out": tokens_out, "elapsed_seconds": elapsed,
                "check_coverage": len({item.check_id for item in findings}) / len(all_specs()),
                "finding_count": len(findings), "classification": classification, "extraction": extraction,
                "checks": checks, "warnings": bundle.warnings,
            })
    completed = [case for case in cases if case["swarm_completed"]]
    latencies = [case["elapsed_seconds"] for case in cases]
    provenance = _provenance()
    provenance.update(model=settings.llm_model_main, provider=settings.llm_provider,
                      semantic_model_enabled=settings.llm_enabled, entrusted_payment_threshold="500000.00")
    report = {
        "split": "dev", "mode": "swarm", "provenance": provenance,
        "summary": {
            "case_count": len(cases), "swarm_completed": len(completed),
            "fallback_count": sum(case["fallback"] for case in cases),
            "tokens_in": sum(case["tokens_in"] for case in cases),
            "tokens_out": sum(case["tokens_out"] for case in cases),
            "median_seconds": statistics.median(latencies), "max_seconds": max(latencies),
            "swarm_only_metrics": _summary(completed) if completed else None,
            "all_cases_including_fallback_metrics": _summary(cases),
        },
        "cases": cases,
        "limitations": [
            "Only synthetic development cases were evaluated; test remains sealed.",
            "Fallback cases are reported separately and never counted as completed swarm runs.",
            "Human reply quality and automatic method evolution are not measured by this batch.",
        ],
    }
    target = Path(output_dir) / f"{stamp}-dev-swarm.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return target, report


def _summary(cases: list[dict[str, Any]]) -> dict[str, Any]:
    metrics = summarize(cases)
    metrics.update(tokens_in=sum(case["tokens_in"] for case in cases),
                   tokens_out=sum(case["tokens_out"] for case in cases))
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an actual configured swarm on dev material only")
    parser.add_argument("--split", choices=["dev"], default="dev")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--case", default=None)
    group.add_argument("--all-dev", action="store_true")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="evals/reports")
    args = parser.parse_args()
    selected = None if args.all_dev else (args.case or "dev-001",)
    path, _ = asyncio.run(run(Settings(), split=args.split, data_dir=args.data_dir,
                             output_dir=args.output_dir, case_ids=selected))
    from loguru import logger
    logger.info("蜂群评测报告已保存：{}", path)


if __name__ == "__main__":
    main()
