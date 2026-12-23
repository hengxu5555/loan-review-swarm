"""Auditable synthetic E1–E6 exercise using the application repository.

Scripted reviewer actions are explicit synthetic fixtures, not real approvals or
model-generated knowledge. Runtime extraction never sees these instructions.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from time import perf_counter

from loguru import logger
from sqlmodel import Session, select

from loanreview.api.contracts import DecisionRequest
from loanreview.config import Settings
from loanreview.ingest.loader import load_case_bundle
from loanreview.review.engine import evaluate_facts
from loanreview.rules.registry import all_specs
from loanreview.schemas import Finding, FindingStatus, Policy, PolicyWhen, Predicate
from loanreview.schemas.report import GroundTruth, derive_verdict
from loanreview.store.models import DecisionRow, PolicyHitRow, RunRow
from loanreview.store.repository import Conflict, Repository

from .metrics import case_metrics, manual_counts, summarize
from .runner import _provenance, score_extraction

REVIEWER = "模拟审核员（演进脚本）"
APPROVER = "模拟口径审批员（演进脚本）"


def _review(repository: Repository, case_id: str) -> list[Finding]:
    run = repository.begin_run(case_id)
    policies = [Policy.model_validate(item) for item in json.loads(run.policy_snapshot)]
    findings = evaluate_facts(repository.facts(case_id), policies, include_history=True)
    repository.finish_run(run.run_id, findings)
    return repository.findings(case_id)


def _snapshot(repository: Repository, case_id: str) -> dict:
    findings = repository.findings(case_id)
    return {
        **manual_counts(findings, all_specs()),
        "verdict": repository.report(case_id).verdict.value,
        "case_status": repository.detail(case_id).case.status,
        "policy_refs": sorted({ref for finding in findings for ref in finding.policy_refs}),
        "findings": [finding.model_dump(mode="json") for finding in findings],
    }


def _clone(repository: Repository, target: Path) -> Repository:
    # SQLite backup includes committed WAL data and makes isolation probes independent.
    with sqlite3.connect(repository.engine.url.database) as source, sqlite3.connect(target) as destination:
        source.backup(destination)
    return Repository(repository.settings.model_copy(update={"db_url": f"sqlite:///{target}"}))


def _probe(repository: Repository, source: Path, case_id: str, check_id: str) -> dict:
    bundle = load_case_bundle(source, case_id=case_id)
    repository.import_case(bundle, source)
    findings = _review(repository, case_id)
    targets = [finding for finding in findings if finding.check_id == check_id]
    return {
        "case_id": case_id,
        "check_id": check_id,
        "statuses": [finding.status.value for finding in targets],
        "policy_refs": sorted({ref for finding in targets for ref in finding.policy_refs}),
        "passed": bool(targets)
        and all(finding.status == FindingStatus.NEEDS_HUMAN and not finding.policy_refs for finding in targets),
    }


def _activate(
    repository: Repository, policy: Policy, scenario: dict, source: Path, audit_root: Path
) -> tuple[dict, dict]:
    trace = {"proposed": policy.model_dump(mode="json")}
    edit = scenario.get("policy_edit")
    if edit:
        # Scope expansion is a separate, explicitly scripted reviewer edit (v2).
        predicates = [
            Predicate(path=item.path, op="in", value=edit["invoice_names"])
            if item.path == "invoices[*].items[*].name.value"
            else item
            for item in policy.when.all
        ]
        draft = policy.model_copy(
            update={
                "title": "模拟钢材品名范围：热轧卷板、冷轧板",
                "when": PolicyWhen(all=predicates),
                "rationale": edit["rationale"],
                "created_by": APPROVER,
            }
        )
        policy = repository.save_policy(draft)
        trace["explicit_reviewer_edit"] = policy.model_dump(mode="json")
    probe_db = audit_root / f"draft-{policy.policy_id}.sqlite3"
    clone = _clone(repository, probe_db)
    try:
        probe = _probe(clone, source, f"probe-draft-{policy.policy_id}", policy.check_id)
    finally:
        clone.engine.dispose()
    probe.update(name="proposed_policy_inactive", audit_database=str(probe_db), policy_id=policy.policy_id)
    active = repository.set_policy_status(policy.policy_id, "ACTIVE", APPROVER, policy.version)
    trace["activated"] = active.model_dump(mode="json")
    return trace, probe


def _sequence_assertions(cases: list[dict]) -> list[dict]:
    by_stage = {case["stage"]: case for case in cases}
    e2, e3, e5, e6 = (by_stage[key] for key in ("E2", "E3", "E5", "E6"))
    return [
        {
            "name": "E2_reuses_P1",
            "passed": e2["after_policy"]["policy_refs"] == ["P-0001@2"]
            and e2["after_policy"]["needs_human_semantic"] == 0,
        },
        {
            "name": "E3_supplier_independent_reuse",
            "passed": e2["supplier"] != e3["supplier"]
            and e3["after_policy"]["policy_refs"] == ["P-0001@2"]
            and e3["after_policy"]["needs_human_semantic"] == 0,
        },
        {
            "name": "E5_equipment_trap_not_released",
            "passed": not e5["after_policy"]["policy_refs"]
            and e5["after_policy"]["needs_human_semantic"] == 1
            and any(
                finding["check_id"] == "C-USE-002"
                and finding["status"] == "fail"
                and finding["producer"]["kind"] == "human"
                for finding in e5["after_human"]["findings"]
            ),
        },
        {
            "name": "E6_combines_two_approved_policies",
            "passed": e6["after_policy"]["policy_refs"] == ["P-0001@2", "P-0002@1"]
            and e6["after_policy"]["needs_human_semantic"] == 0,
        },
        {
            "name": "unresolved_visual_items_preserved",
            "passed": all(
                case["after_human"]["needs_human_visual"] == case["baseline"]["needs_human_visual"] > 0
                and case["finalize_blocked"]
                for case in cases
            ),
        },
    ]


def _write_markdown(target: Path, report: dict) -> None:
    lines = [
        "# E1–E6 本地演进评测（模拟人审）",
        "",
        "仅使用合成材料和显式脚本化审核员，不调用模型。人工列均按 finding 计数。",
        "",
        "| 场景 | 无口径人工：全部/语义 | 生效口径后：全部/语义 | 人审后：全部/语义 | 命中 | 定稿受阻 |",
        "|---|---:|---:|---:|---|---|",
    ]
    for case in report["cases"]:
        counts = [
            f"{case[stage]['needs_human']}/{case[stage]['needs_human_semantic']}"
            for stage in ("baseline", "after_policy", "after_human")
        ]
        lines.append(
            f"| {case['stage']} | {' | '.join(counts)} | "
            f"{', '.join(case['after_policy']['policy_refs']) or '—'} | {case['finalize_blocked']} |"
        )
    lines.extend(["", "## 隔离与陷阱验证", ""])
    lines.extend(f"- {item['name']}: {'PASS' if item['passed'] else 'FAIL'}" for item in report["assertions"])
    lines.extend(["", "## 限制", "", *[f"- {item}" for item in report["limitations"]]])
    lines.extend(["", f"审计数据库：`{report['audit_database']}`", ""])
    target.with_suffix(".md").write_text("\n".join(lines))


def run_evolution(
    data_dir: str | Path = "data",
    output_dir: str | Path = "evals/reports",
    state_dir: str | Path = "var/evolution",
) -> tuple[Path, dict]:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    audit_root = Path(state_dir).resolve() / stamp
    audit_root.mkdir(parents=True, exist_ok=False)
    database = audit_root / "sequence.sqlite3"
    repository = Repository(
        Settings(
            db_url=f"sqlite:///{database}",
            data_dir=Path(data_dir),
            var_dir=audit_root,
            entrusted_payment_threshold=Decimal("500000.00"),
        )
    )
    cases, assertions, policy_steps = [], [], []
    try:
        for number in range(1, 7):
            source = Path(data_dir) / "evolution" / f"evolution-{number:03d}"
            scenario_path = source / "evolution_scenario.json"
            if not scenario_path.exists():
                raise ValueError("E1–E6 fixtures are outdated; regenerate only --split evolution")
            scenario = json.loads(scenario_path.read_text())
            if scenario.get("schema") != "synthetic-evolution-v1" or scenario.get("stage") != f"E{number}":
                raise ValueError(f"invalid evolution scenario: {source.name}")
            started = perf_counter()
            # The loader consumes source materials; fixture answers are read only after review.
            bundle = load_case_bundle(source)
            repository.import_case(bundle, source)
            case_id = bundle.facts.case_id
            facts = repository.facts(case_id)
            baseline = evaluate_facts(facts)
            current = _review(repository, case_id)
            after_policy = _snapshot(repository, case_id)
            trace = None
            action = scenario.get("human_action")
            if action:
                candidates = [finding for finding in current if finding.check_id == action["check_id"]]
                if len(candidates) != 1 or candidates[0].status != FindingStatus.NEEDS_HUMAN:
                    raise ValueError(f"{scenario['stage']} no longer has its declared manual finding")
                response = repository.decide(
                    candidates[0].finding_id,
                    DecisionRequest(
                        reviewer=REVIEWER, **{key: action[key] for key in ("action", "comment", "promote_to_policy")}
                    ),
                )
                trace = response.model_dump(mode="json")
                if response.policy:
                    policy_step, probe = _activate(repository, response.policy, scenario, source, audit_root)
                    policy_steps.append({"stage": scenario["stage"], **policy_step})
                    assertions.append(probe)
            after_human = _snapshot(repository, case_id)
            finalize_blocked = False
            try:
                repository.adjudication_complete(case_id)
                repository.finalize(case_id)
            except Conflict:
                finalize_blocked = True
            truth = GroundTruth.model_validate_json((source / "ground_truth.json").read_text())
            classification, extraction = score_extraction(bundle, source)
            cases.append(
                {
                    "case_id": case_id,
                    "stage": scenario["stage"],
                    "description": scenario["description"],
                    "supplier": facts.payee_license.name.value if facts.payee_license else None,
                    "baseline": {
                        **manual_counts(baseline, all_specs()),
                        "verdict": derive_verdict(baseline, all_specs()).value,
                    },
                    "after_policy": after_policy,
                    "human_action": trace,
                    "after_human": after_human,
                    "finalize_blocked": finalize_blocked,
                    "classification": classification,
                    "extraction": extraction,
                    "checks": case_metrics(
                        truth, current, all_specs(), bundle.documents, derive_verdict(current, all_specs())
                    ),
                    "warnings": bundle.warnings,
                    "elapsed_seconds": perf_counter() - started,
                }
            )
        policies = repository.policies(history=True)
        with Session(repository.engine) as session:
            hits = [row.model_dump() for row in session.exec(select(PolicyHitRow)).all()]
            decisions = [json.loads(row.payload) for row in session.exec(select(DecisionRow)).all()]
            runs = [row.model_dump() for row in session.exec(select(RunRow)).all()]
        # The main sequence keeps approved policies; retirement occurs in a backed-up repository.
        retired_database = audit_root / "retired.sqlite3"
        retired = _clone(repository, retired_database)
        try:
            retired.set_policy_status("P-0001", "RETIRED", APPROVER, 2)
            probe = _probe(retired, Path(data_dir) / "evolution/evolution-002", "probe-retired", "C-USE-002")
            assertions.append({"name": "retired_policy_inactive", "audit_database": str(retired_database), **probe})
            preserved = retired.findings("evolution-002")
            assertions.append(
                {
                    "name": "retirement_preserves_historical_evidence",
                    "passed": any(f.policy_refs == ["P-0001@2"] for f in preserved),
                }
            )
        finally:
            retired.engine.dispose()
        fresh_database = audit_root / "fresh.sqlite3"
        fresh = Repository(repository.settings.model_copy(update={"db_url": f"sqlite:///{fresh_database}"}))
        try:
            probe = _probe(fresh, Path(data_dir) / "evolution/evolution-002", "probe-fresh", "C-USE-002")
            assertions.append(
                {"name": "fresh_repository_has_no_policy_leak", "audit_database": str(fresh_database), **probe}
            )
        finally:
            fresh.engine.dispose()
        assertions.extend(_sequence_assertions(cases))
        expected_hits = {
            ("evolution-002", "P-0001", 2),
            ("evolution-003", "P-0001", 2),
            ("evolution-006", "P-0001", 2),
            ("evolution-006", "P-0002", 1),
        }
        assertions.append(
            {
                "name": "policy_hits_persisted",
                "passed": len(hits) == 4
                and {(hit["case_id"], hit["policy_id"], hit["version"]) for hit in hits} == expected_hits,
            }
        )
        lineage_valid = True
        for case in cases:
            history = {finding.finding_id: finding for finding in repository.findings(case["case_id"], current=False)}
            for finding in repository.findings(case["case_id"]):
                if finding.policy_refs:
                    parent = history.get(finding.supersedes or "")
                    lineage_valid &= bool(
                        parent
                        and parent.status == FindingStatus.NEEDS_HUMAN
                        and parent.subject_key == finding.subject_key
                        and parent.case_id == finding.case_id
                    )
        assertions.append({"name": "policy_findings_retain_original_evidence_chain", "passed": lineage_valid})
        summary = summarize(cases)
        for stage in ("baseline", "after_policy", "after_human"):
            for key in ("needs_human", "needs_human_semantic", "needs_human_visual"):
                summary[f"{stage}_{key}"] = sum(case[stage][key] for case in cases)
        summary.update(
            policy_hit_count=len(hits),
            simulated_human_decisions=len(decisions),
            active_policy_count=len(repository.policies(active_only=True)),
            semantic_manual_reduction=1
            - summary["after_policy_needs_human_semantic"] / summary["baseline_needs_human_semantic"],
            evolution_assertions_failed=sum(not item["passed"] for item in assertions),
        )
        report = {
            "created_at": datetime.now(UTC).isoformat(),
            "split": "evolution",
            "mode": "pipeline",
            "scope": "repository-policy-evolution",
            "visual_profile": "manual-review-default",
            "provenance": {**_provenance(), "policy_versions": [f"{p.policy_id}@{p.version}" for p in policies]},
            "summary": summary,
            "cases": cases,
            "policy_steps": policy_steps,
            "policies": [p.model_dump(mode="json") for p in policies],
            "policy_hits": hits,
            "human_decisions": decisions,
            "runs": runs,
            "assertions": assertions,
            "audit_database": str(database),
            "limitations": [
                "Synthetic fixtures and explicitly scripted simulated reviewers/approvers; not actual bank approvals.",
                "No LLM is configured. E5 stays needs_human until an explicit simulated OVERRIDE_FAIL; "
                "no automatic semantic failure is claimed.",
                "Default visual profile leaves all seal/signature items unresolved. Semantic zero does not mean "
                "zero total human work or permission to finalize.",
                "P1's hot/cold-rolled scope expansion is a separately saved reviewer edit, "
                "not inferred automatically from E1.",
                "Metrics score findings after active policies but before same-case manual decisions; "
                "independent truth is never rewritten.",
                "Six digital synthetic cases and one approved scope are a workflow exercise, "
                "not production accuracy or regulatory standards. Test split was not opened.",
            ],
        }
        target = Path(output_dir) / f"{stamp}-evolution-pipeline-manual-policy.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        _write_markdown(target, report)
        return target, report
    finally:
        repository.engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--output-dir", default="evals/reports")
    parser.add_argument("--state-dir", default="var/evolution")
    args = parser.parse_args()
    target, report = run_evolution(args.data_dir, args.output_dir, args.state_dir)
    logger.info("Evolution report: {}\n{}", target, json.dumps(report["summary"], ensure_ascii=False))
    if report["summary"]["evolution_assertions_failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
