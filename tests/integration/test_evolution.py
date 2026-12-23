"""E1–E6 source-PDF, human decision and repository policy lifecycle regression."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from sqlmodel import Session, select

from datagen.generate import generate
from evals.evolution import run_evolution
from loanreview.config import Settings
from loanreview.store.models import DecisionRow, PolicyHitRow, RunRow
from loanreview.store.repository import Repository


@pytest.fixture(scope="module")
def evolution_report(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, Path]:
    root = tmp_path_factory.mktemp("evolution")
    data = root / "data"
    generated = generate(out=data, splits=("evolution",))
    assert len(generated) == 66
    protected = list((data / "evolution").glob("*/ground_truth.json"))
    protected.extend((data / "evolution").glob("*/facts_truth.json"))
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in protected}
    path, report = run_evolution(data, root / "reports", root / "state")
    assert before == {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in protected}
    return path, report, data


def test_six_stages_reuse_two_approved_policies_without_hiding_visual_work(evolution_report) -> None:
    path, report, _ = evolution_report
    assert path.exists() and path.with_suffix(".md").exists()
    assert report["visual_profile"] == "manual-review-default"
    assert [case["stage"] for case in report["cases"]] == [f"E{i}" for i in range(1, 7)]
    assert report["summary"]["evolution_assertions_failed"] == 0, report["assertions"]
    assert report["summary"]["baseline_needs_human_semantic"] == 7
    assert report["summary"]["after_policy_needs_human_semantic"] == 3
    assert report["summary"]["after_human_needs_human_semantic"] == 0
    assert report["summary"]["after_human_needs_human"] == 54
    assert report["summary"]["visual_fields_unmeasured"] == 54
    assert report["summary"]["verdict_accuracy"] == 0
    assert report["summary"]["policy_hit_count"] == 4
    assert report["summary"]["simulated_human_decisions"] == 3
    assert all(case["finalize_blocked"] for case in report["cases"])
    assert all(case["after_human"]["case_status"] == "awaiting_human" for case in report["cases"])
    assert report["cases"][-1]["after_policy"]["needs_human"] == 9
    assert report["cases"][-1]["after_policy"]["needs_human_semantic"] == 0


def test_explicit_edit_approval_and_trap_are_not_automatic_learning(evolution_report) -> None:
    _, report, _ = evolution_report
    first, second = report["policy_steps"]
    assert first["proposed"]["status"] == "PROPOSED"
    assert first["proposed"]["version"] == 1
    assert first["proposed"]["when"]["all"][0]["value"] == "热轧卷板"
    edited = first["explicit_reviewer_edit"]
    assert edited["version"] == 2 and edited["status"] == "PROPOSED"
    assert edited["when"]["all"][0] == {
        "path": "invoices[*].items[*].name.value",
        "op": "in",
        "value": ["热轧卷板", "冷轧板"],
    }
    assert first["activated"]["approved_by"] == "模拟口径审批员（演进脚本）"
    assert second["activated"]["check_id"] == "C-USE-005"
    trap = report["cases"][4]
    before = [f for f in trap["after_policy"]["findings"] if f["check_id"] == "C-USE-002"]
    after = [f for f in trap["after_human"]["findings"] if f["check_id"] == "C-USE-002"]
    assert len(before) == 1 and before[0]["status"] == "needs_human" and not before[0]["policy_refs"]
    assert len(after) == 1 and after[0]["status"] == "fail" and after[0]["producer"]["kind"] == "human"
    assert trap["human_action"]["policy"] is None
    e2, e3 = report["cases"][1:3]
    assert e2["supplier"] != e3["supplier"]
    assert e2["after_policy"]["policy_refs"] == e3["after_policy"]["policy_refs"] == ["P-0001@2"]


def test_audit_is_persistent_and_isolation_probes_have_real_repositories(evolution_report) -> None:
    _, report, _ = evolution_report
    repository = Repository(Settings(db_url=f"sqlite:///{report['audit_database']}"))
    try:
        with Session(repository.engine) as session:
            assert len(session.exec(select(DecisionRow)).all()) == 3
            assert len(session.exec(select(PolicyHitRow)).all()) == 4
            runs = session.exec(select(RunRow)).all()
            assert len(runs) == 6
            snapshots = {run.case_id: json.loads(run.policy_snapshot) for run in runs}
            assert snapshots["evolution-001"] == []
            assert len(snapshots["evolution-002"]) == 1
            assert len(snapshots["evolution-006"]) == 2
        assert len(repository.policies(active_only=True)) == 2
    finally:
        repository.engine.dispose()
    probes = [item for item in report["assertions"] if "audit_database" in item]
    assert len(probes) == 4
    for probe in probes:
        assert Path(probe["audit_database"]).is_file()
        assert probe["passed"] and probe["statuses"] == ["needs_human"] and probe["policy_refs"] == []


def test_source_fixture_values_and_expected_trap_are_declared_independently(evolution_report) -> None:
    _, _, data = evolution_report
    for number in range(1, 7):
        source = data / "evolution" / f"evolution-{number:03d}"
        scenario = json.loads((source / "evolution_scenario.json").read_text())
        metadata = json.loads((source / "case.json").read_text())
        assert "human_action" not in metadata and "policy_edit" not in metadata
        truth = json.loads((source / "ground_truth.json").read_text())
        expected = next(f for f in truth["expected_findings"] if f["check_id"] == "C-USE-002")
        assert expected["status"] == ("fail" if number == 5 else "pass")
        fields = json.loads((source / "facts_truth.json").read_text())["documents"]
        invoice = next(value for name, value in fields.items() if "invoice" in name)
        assert invoice["items.0.name"] == scenario["invoice_name"]
