"""Dev-only image visibility evaluation for the explicitly known synthetic layout.

Source PDFs are parsed and reviewed before scoring. Template/scenario declarations
only supply expected values for scoring; they never enter runtime extraction.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from time import perf_counter

import yaml
from loguru import logger

from datagen.generate import base_documents, inject
from loanreview.extraction.seals import synthetic_demo_seal_config
from loanreview.ingest.loader import ParsedCase, load_case_bundle
from loanreview.parsing.render import render_page
from loanreview.review.engine import evaluate_facts
from loanreview.rules.registry import all_specs
from loanreview.schemas.facts import InvoiceRegistryEntry
from loanreview.schemas.report import GroundTruth, derive_verdict

from .metrics import case_metrics, ratio, summarize
from .runner import _provenance, score_extraction

VISUAL_FIELDS = ("seals.borrower_seal", "seals.counterparty_seal", "seals.legal_rep_signature")


def declared_truth(root: Path, scenario_path: Path) -> tuple[dict, str]:
    """Recover fixture-only annotations without running the detector/rule engine.

    Current field truth predates visual fields. A separate explicit visual-truth
    file takes precedence, including unknown/null labels. Otherwise the fixed
    synthetic renderer contract and declared defect plan supply the annotation.
    """
    explicit = root / "visual_truth.json"
    if explicit.is_file():
        return json.loads(explicit.read_text())["documents"], "explicit visual_truth.json"
    plan = yaml.safe_load(scenario_path.read_text())
    entry = next(((index, item) for index, item in enumerate(plan["cases"], 1) if item["id"] == root.name), None)
    if entry is None:
        return {}, "no declared synthetic case; visual truth unknown"
    index, scenario = entry
    documents = base_documents(root.name, (int(plan["seed"]) % 10000) * 100 + index)
    inject(documents, scenario["defects"])
    expected = {}
    for document in documents:
        if document["version_label"] != "signed" or document["doc_type"] not in {
            "loan_contract",
            "guarantee_contract",
            "trade_contract",
        }:
            continue
        expected[document["file_name"]] = {
            "seals.borrower_seal": document.get("seal"),
            # Explicit template-v1 rendering contract: these two marks are
            # always drawn; the defect injector only removes the borrower seal.
            "seals.counterparty_seal": True,
            "seals.legal_rep_signature": True,
        }
    return expected, "synthetic-a4-v1 renderer contract plus declared dev scenario defects"


def score_visibility(bundle: ParsedCase, expected: dict) -> dict:
    predicted = {doc.file_name: doc for doc in bundle.documents}
    rows = []
    filenames = set(expected) | {
        doc.file_name
        for doc in bundle.documents
        if doc.version_label == "signed"
        and doc.doc_type.value
        in {
            "loan_contract",
            "guarantee_contract",
            "mortgage_contract",
            "trade_contract",
        }
    }
    for filename in sorted(filenames):
        labels = expected.get(filename) or {}
        document = predicted.get(filename)
        fields = {field.field_key: field for field in bundle.fields.get(document.doc_id if document else "", [])}
        for key in VISUAL_FIELDS:
            value = labels.get(key)
            expected_value = value if isinstance(value, bool) else None
            actual = fields.get(key)
            actual_value = (
                actual.value
                if actual is not None
                and isinstance(actual.value, bool)
                and actual.extractor == "vision"
                and actual.evidence is not None
                and actual.evidence.bbox is not None
                else None
            )
            rows.append(
                {
                    "file_name": filename,
                    "field_key": key,
                    "expected": expected_value,
                    "actual": actual_value,
                    "confidence": actual.confidence if actual else 0,
                    "evidence": actual.evidence.model_dump(mode="json") if actual and actual.evidence else None,
                }
            )
    known = [row for row in rows if row["expected"] is not None]
    measured = [row for row in known if row["actual"] is not None]
    correct = sum(row["actual"] is row["expected"] for row in measured)
    return {
        "regions": len(rows),
        "truth_known": len(known),
        "truth_unknown": len(rows) - len(known),
        "measured": len(measured),
        "unknown": len(known) - len(measured),
        "correct": correct,
        "expected_visible": sum(row["expected"] is True for row in known),
        "expected_missing": sum(row["expected"] is False for row in known),
        "false_visible_missing": sum(row["expected"] is False and row["actual"] is True for row in measured),
        "false_missing_visible": sum(row["expected"] is True and row["actual"] is False for row in measured),
        "rows": rows,
    }


def run_visual(
    data_dir: str | Path = "data",
    output_dir: str | Path = "evals/reports",
    scenarios: str | Path = "datagen/scenarios/dev.yaml",
) -> tuple[Path, dict]:
    split_root = Path(data_dir) / "dev"
    scenario_path = Path(scenarios)
    cases = []
    for root in sorted(path for path in split_root.iterdir() if path.is_dir() and (path / "docs").is_dir()):
        started = perf_counter()
        bundle = load_case_bundle(root, seal_config=synthetic_demo_seal_config())
        # The external invoice registry fixture is intentionally separate from
        # material inputs and all ground-truth answers, as in the baseline run.
        fixture = json.loads((root / "evaluation_context.json").read_text())
        bundle.facts.invoice_registry = [
            InvoiceRegistryEntry.model_validate(item) for item in fixture["invoice_registry"]
        ]
        bundle.facts.entrusted_payment_threshold = Decimal("500000.00")
        findings = evaluate_facts(bundle.facts)
        verdict = derive_verdict(findings, all_specs())
        # All evaluation answer reads happen after runtime extraction/review.
        classification, extraction = score_extraction(bundle, root)
        expected, source = declared_truth(root, scenario_path)
        visible = score_visibility(bundle, expected)
        visible["truth_source"] = source
        image_paths = {}
        for document in bundle.documents:
            if document.file_name in expected:
                source_path = root / "docs" / document.file_name
                image_paths[document.file_name] = str(render_page(source_path, document.pages, scale=2.0).resolve())
        visible["page_images"] = image_paths
        truth = GroundTruth.model_validate_json((root / "ground_truth.json").read_text())
        cases.append(
            {
                "case_id": root.name,
                "classification": classification,
                "extraction": extraction,
                "checks": case_metrics(truth, findings, all_specs(), bundle.documents, verdict),
                "visual": visible,
                "warnings": bundle.warnings,
                "elapsed_seconds": perf_counter() - started,
            }
        )
    if not cases:
        raise ValueError("no dev cases found")
    summary = summarize(cases)
    for key in (
        "regions",
        "truth_known",
        "truth_unknown",
        "measured",
        "unknown",
        "correct",
        "expected_visible",
        "expected_missing",
        "false_visible_missing",
        "false_missing_visible",
    ):
        summary["visual_" + key] = sum(case["visual"][key] for case in cases)
    summary["visual_field_accuracy"] = ratio(summary["visual_correct"], summary["visual_truth_known"])
    summary["visual_measured_accuracy"] = ratio(summary["visual_correct"], summary["visual_measured"])
    summary["visual_field_coverage"] = ratio(summary["visual_measured"], summary["visual_truth_known"])
    provenance = _provenance()
    provenance["visual_layout"] = "synthetic-a4-v1"
    provenance["visual_detector_sha256"] = sha256(Path("src/loanreview/extraction/seals.py").read_bytes()).hexdigest()
    provenance["scenario_sha256"] = sha256(scenario_path.read_bytes()).hexdigest()
    provenance["synthetic_generator_sha256"] = sha256(Path("datagen/generate.py").read_bytes()).hexdigest()
    report = {
        "split": "dev",
        "mode": "pipeline",
        "profile": "synthetic_visual",
        "scope": "signed_contract_visibility",
        "provenance": provenance,
        "summary": summary,
        "cases": cases,
        "limitations": [
            "Known synthetic A4 layout only; not ordinary uploads, signature identity, "
            "legal validity or authentication.",
            "Primary visual denominator includes three configured regions on signed contracts only; "
            "approved copies excluded.",
            "Expected values come from the independent synthetic renderer contract/defect declaration, "
            "not detector predictions.",
            "Missing/null expected values are excluded from accuracy and reported as truth_unknown; "
            "unknown predictions remain in the full denominator.",
            "Only one intentionally absent borrower seal in the standard dev plan; "
            "no natural handwriting, forged seals, or real scan visual benchmark.",
            "Semantic items remain unresolved without a model; final verdicts use the original "
            "independent business truth without rewriting it.",
            "This separate report does not replace the conservative default baseline "
            "or establish Chinese scanned-field accuracy.",
        ],
    }
    target = Path(output_dir) / (datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "-dev-pipeline-synthetic_visual.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    markdown = ["# dev / pipeline / synthetic_visual", "", "| Metric | Value |", "|---|---|"]
    markdown.extend(f"| {key} | {'unmeasured' if value is None else value} |" for key, value in summary.items())
    markdown.extend(["", "## Scope and limitations", "", *[f"- {text}" for text in report["limitations"]]])
    markdown.extend(["", "## Case verdicts", "", "| Case | Expected | Actual | Human items |", "|---|---|---|---|"])
    markdown.extend(
        f"| {case['case_id']} | {case['checks']['expected_verdict']} | "
        f"{case['checks']['actual_verdict']} | {case['checks']['needs_human']} |"
        for case in cases
    )
    target.with_suffix(".md").write_text("\n".join(markdown) + "\n")
    return target, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="evals/reports")
    parser.add_argument("--scenarios", default="datagen/scenarios/dev.yaml")
    args = parser.parse_args()
    target, report = run_visual(args.data_dir, args.output_dir, args.scenarios)
    logger.info("Synthetic visibility report: {}\n{}", target, json.dumps(report["summary"], ensure_ascii=False))
    if report["summary"]["blocker_false_releases"] or report["summary"]["visual_false_visible_missing"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
