"""Run source extraction first, then read answers exclusively for scoring."""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from loguru import logger

from loanreview.ingest.loader import ParsedCase, load_case_bundle
from loanreview.schemas.facts import InvoiceRegistryEntry
from loanreview.schemas.report import GroundTruth, derive_verdict

from .metrics import case_metrics, summarize


def _equal(actual: object, expected: object) -> bool:
    if isinstance(actual, Decimal):
        return actual == Decimal(str(expected))
    if isinstance(actual, date):
        return actual.isoformat() == expected
    return actual == expected


def score_extraction(bundle: ParsedCase, root: Path) -> tuple[dict, dict]:
    manifest = json.loads((root / "manifest.json").read_text())
    predicted = {doc.file_name: doc for doc in bundle.documents}
    classification = {
        "total": len(manifest),
        "correct": sum(
            item["file_name"] in predicted and predicted[item["file_name"]].doc_type.value == item["doc_type"]
            for item in manifest
        ),
    }
    truth = json.loads((root / "facts_truth.json").read_text())["documents"]
    total = correct = 0
    misses = []
    for filename, expected in truth.items():
        document = predicted.get(filename)
        actual = {field.field_key: field.value for field in bundle.fields.get(document.doc_id if document else "", [])}
        for key, value in expected.items():
            total += 1
            if key in actual and _equal(actual[key], value):
                correct += 1
            else:
                misses.append({"file": filename, "field": key, "expected": value, "actual": str(actual.get(key))})
    return classification, {"total": total, "correct": correct, "misses": misses}


def reserve_test_run(root: Path, mode: str, final: bool) -> None:
    if not final:
        raise ValueError("test split is reserved for final evaluation; --i-know-this-is-final is required")
    marker = root / f".opened-{mode}"
    # Atomic creation prevents accidental concurrent or repeat evaluation.
    with marker.open("x", encoding="utf-8") as stream:
        stream.write(datetime.now(UTC).isoformat())
    (root / ".opened").touch(exist_ok=True)


def _provenance() -> dict:
    result = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    prompts = {
        str(path): sha256(path.read_bytes()).hexdigest()
        for path in sorted(Path("src/loanreview").glob("**/prompts/*.md"))
    }
    return {
        "git_commit": result.stdout.strip() if result.returncode == 0 else "uncommitted-workspace",
        "model": "none-local-pipeline",
        "policy_versions": [],
        "prompt_hashes": prompts,
        "spec_hashes": {
            path.name: sha256(path.read_bytes()).hexdigest()
            for path in sorted(Path("src/loanreview/extraction/specs").glob("*.yaml"))
        },
    }


def run(
    split: str = "dev",
    mode: str = "pipeline",
    data_dir: str | Path = "data",
    output_dir: str | Path = "evals/reports",
    only: str | None = None,
    final: bool = False,
) -> tuple[Path, dict]:
    if mode != "pipeline":
        raise ValueError(
            "swarm evaluation requires a configured model-backed runner; pipeline results cannot be relabeled swarm"
        )
    if split == "evolution" and only is None:
        from .evolution import run_evolution

        return run_evolution(data_dir, output_dir)
    split_root = Path(data_dir) / split
    if split == "test":
        reserve_test_run(split_root, mode, final)
    cases = []
    for root in sorted(path for path in split_root.iterdir() if path.is_dir() and (path / "docs").exists()):
        started = perf_counter()
        bundle = load_case_bundle(root)
        classification, extraction = score_extraction(bundle, root)
        metrics = {}
        if only is None:
            from loanreview.review.engine import evaluate_facts
            from loanreview.rules.registry import all_specs

            fixture = json.loads((root / "evaluation_context.json").read_text())
            bundle.facts.invoice_registry = [
                InvoiceRegistryEntry.model_validate(item) for item in fixture["invoice_registry"]
            ]
            # Trusted demo configuration is injected outside the document loader.
            bundle.facts.entrusted_payment_threshold = Decimal("500000.00")
            findings = evaluate_facts(bundle.facts)
            truth = GroundTruth.model_validate_json((root / "ground_truth.json").read_text())
            verdict = derive_verdict(findings, all_specs())
            metrics = case_metrics(truth, findings, all_specs(), bundle.documents, verdict)
        cases.append(
            {
                "case_id": root.name,
                "classification": classification,
                "extraction": extraction,
                "checks": metrics,
                "warnings": bundle.warnings,
                "elapsed_seconds": perf_counter() - started,
            }
        )
    if not cases:
        raise ValueError("no generated cases found")
    summary = summarize(cases)
    report = {
        "split": split,
        "mode": mode,
        "scope": only or "pipeline",
        "provenance": _provenance(),
        "summary": summary,
        "cases": cases,
        "limitations": [
            "All fixture pages are digital PDF; OCR accuracy is unmeasured.",
            "Visual seals and unresolved semantics require human review; "
            "verdict accuracy is reported without rewriting truth.",
            "Two synthetic layouts, one page per document; this is not representative production accuracy.",
            "本报告为静态基线；口径审批与后案复用见独立E1–E6演进报告。",
        ],
    }
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    target = Path(output_dir) / f"{stamp}-{split}-{mode}-{only or 'full'}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    md = [f"# {split} / {mode} / {only or 'full'}", "", "| Metric | Value |", "|---|---|"]
    md.extend(f"| {key} | {'未测' if value is None else value} |" for key, value in summary.items())
    md.extend(["", "## Limitations", "", *[f"- {item}" for item in report["limitations"]]])
    target.with_suffix(".md").write_text("\n".join(md) + "\n")
    return target, report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test", "evolution"], default="dev")
    parser.add_argument("--mode", choices=["pipeline", "swarm"], default="pipeline")
    parser.add_argument("--only", choices=["classify", "extract"])
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="evals/reports")
    parser.add_argument("--i-know-this-is-final", action="store_true")
    args = parser.parse_args()
    path, report = run(args.split, args.mode, args.data_dir, args.output_dir, args.only, args.i_know_this_is_final)
    logger.info("Evaluation report: {}\n{}", path, json.dumps(report["summary"], ensure_ascii=False))
    if (
        report["summary"]["blocker_false_releases"]
        or report["summary"]["uncovered_expected_checks"]
        or report["summary"].get("evolution_assertions_failed", 0)
    ):
        raise SystemExit(1)
    baseline = Path("evals/baseline.json")
    if baseline.exists() and args.only is None and args.split != "evolution":
        previous = json.loads(baseline.read_text()).get("summary", {})
        for name in (
            "classification_accuracy",
            "digital_field_accuracy",
            "check_recall",
            "check_precision",
            "verdict_accuracy",
        ):
            old, new = previous.get(name), report["summary"].get(name)
            if old is not None and new is not None and new < old - 0.02:
                logger.error("Metric {} regressed from {} to {}", name, old, new)
                raise SystemExit(1)


if __name__ == "__main__":
    main()
