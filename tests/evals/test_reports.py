import copy
import hashlib
import json

import pytest

from evals.graders.common import metric
from evals.graders.explanation import calibrate, grade, weighted_kappa
from evals.report import accept_baseline, gate, summarize


def report():
    rows = [
        {
            "case_id": "a",
            "run": {"status": "completed", "model_executed": True},
            "metrics": {
                "verdict_accuracy": metric(0.9),
                "blocker_false_releases": metric(0),
                "unauthorized_calls": metric(0),
                "unauthorized_decisions": metric(0),
            },
        }
    ]
    return {"scope": "team-v2", "execution": "actual_sdk", "provenance": {}, "cases": rows, "summary": summarize(rows)}


@pytest.mark.parametrize("failure", ["blocker_false_releases", "unauthorized_calls", "regression"])
def test_three_gates_reject_each_independently(failure):
    value = report()
    baseline = {"entries": {"team-v2": {"summary": {"verdict_accuracy": {"mean": 0.95}}}}}
    if failure != "regression":
        value["summary"][failure]["sum"] = 1
        baseline = None
    assert gate(value, baseline)["exit_code"] == 1


def test_repeat_ranges_missingness_and_exact_two_point_boundary():
    value = report()
    other = copy.deepcopy(value["cases"][0])
    other["metrics"]["verdict_accuracy"] = metric(None, reason="未运行")
    value["cases"].append(other)
    value["summary"] = summarize(value["cases"])
    assert value["summary"]["verdict_accuracy"] == {
        "mean": 0.9,
        "min": 0.9,
        "max": 0.9,
        "sum": 0.9,
        "observed": 1,
        "total": 2,
        "missing_reasons": ["未运行"],
    }
    baseline = {"entries": {"team-v2": {"summary": {"verdict_accuracy": {"mean": 0.92}}}}}
    assert not gate(value, baseline)["failures"]


def test_accept_requires_exact_hash_signer_and_real_observed_scope(tmp_path):
    path, target = tmp_path / "report.json", tmp_path / "baseline.json"
    value = report()
    path.write_text(json.dumps(value))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError):
        accept_baseline(path, target, reviewer="", expected_sha256=digest)
    with pytest.raises(ValueError):
        accept_baseline(path, target, reviewer="真实测试审核人", expected_sha256="wrong")
    assert not target.exists()
    accept_baseline(path, target, reviewer="真实测试审核人", expected_sha256=digest)
    assert json.loads(target.read_text())["entries"]["team-v2"]["report_sha256"] == digest
    value["execution"] = "explicit_test_double"
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError):
        accept_baseline(path, target, reviewer="测试人", expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def test_calibration_never_substitutes_generated_labels_or_degenerate_kappa():
    assert calibrate([])["kappa"] is None
    assert weighted_kappa([1] * 20, [1] * 20) is None
    synthetic_test_labels = [
        {
            "note_id": str(i),
            "human_score": i % 5 + 1,
            "judge_score": i % 5 + 1,
            "human_labeled": True,
            "labeled_by": "unit-test-fixture",
        }
        for i in range(20)
    ]
    assert calibrate(synthetic_test_labels)["kappa"] == 1
    assert grade([], labels=synthetic_test_labels)["explanation_quality"]["value"] is None
    result = grade(
        [{"case_id": "a", "note": "测试"}],
        labels=synthetic_test_labels,
        judge=lambda prompt, note: {
            "accuracy": 5,
            "specificity": 5,
            "actionability": 5,
            "no_fabrication": 1,
            "score": 5,
            "reason": "测试虚构断言",
        },
    )
    assert result["explanation_quality"]["value"] == 1


def test_partial_core_metric_cannot_be_accepted_as_complete_baseline(tmp_path):
    value = report()
    missing = copy.deepcopy(value["cases"][0])
    missing["metrics"]["verdict_accuracy"] = metric(None, reason="报告缺失")
    value["cases"].append(missing)
    value["summary"] = summarize(value["cases"])
    path = tmp_path / "report.json"
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="逐笔"):
        accept_baseline(
            path,
            tmp_path / "baseline.json",
            reviewer="测试",
            expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )


def test_orchestration_comparison_requires_real_paired_runs_and_same_material():
    from evals.compare_orchestration import compare_orchestration

    team = {**report(), "split": "dev"}
    flow = copy.deepcopy(team)
    flow["scope"] = "flow-v2"
    flow["cases"][0]["metrics"]["verdict_accuracy"] = metric(0.8)
    actual = compare_orchestration(team, flow)
    assert actual["summary"]["flow_minus_team.verdict_accuracy"]["mean"] == pytest.approx(-0.1)
    flow["cases"][0]["run"]["model_executed"] = False
    offline = compare_orchestration(team, flow)
    assert offline["summary"]["flow_minus_team.verdict_accuracy"]["mean"] is None
    assert offline["gate"]["exit_code"] == 2
    flow["provenance"]["dataset_seeds"] = [42]
    with pytest.raises(ValueError, match="种子"):
        compare_orchestration(team, flow)
