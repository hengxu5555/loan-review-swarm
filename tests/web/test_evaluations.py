import json

from fastapi.testclient import TestClient

from loanreview.web.app import create_app
from loanreview.web.assets import evaluation_index

from .test_core import configuration, login


def test_whitelisted_comparison_and_evolution_keep_null_and_denominators(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    metric = {"mean": None, "observed": 0, "total": 6, "missing_reasons": ["模型未运行"]}
    comparison = {
        "schema": "loanreview-evaluation-v2",
        "scope": "orchestration-comparison-v2",
        "split": "dev",
        "execution": "not_run",
        "cases": [],
        "summary": {"team.verdict_accuracy": metric},
        "provenance": {"team": {"models": {"main": "unconfigured"}}},
    }
    (reports / "comparison.json").write_text(json.dumps(comparison))
    sequence = {
        "schema": "loanreview-evaluation-v2",
        "scope": "evolution-agents-v2",
        "split": "evolution",
        "cases": [
            {
                "case_id": "evolution-001",
                "run": {"model_executed": False},
                "metrics": {"evolution_manual_items": {"value": 0, "observed": True}},
                "initial_manual_counts": None,
            }
        ],
        "summary": {},
    }
    (reports / "report.json").write_text(json.dumps(sequence))
    with TestClient(create_app(configuration(tmp_path, reports_dir=reports), runtime=None)) as client:
        login(client)
        items = client.get("/api/v2/evaluations").json()["items"]
        assert len(items) == 2
        compare = next(item for item in items if item["kind"] == "comparison")
        assert compare["metrics"]["team.verdict_accuracy"] == metric
        assert compare["models"]["team"] == {"main": "unconfigured"}
        evolution = next(item for item in items if item["kind"] == "evolution")
        assert evolution["cases"][0]["initial_manual_counts"] is None
        assert evolution["cases"][0]["metrics"]["evolution_manual_items"]["value"] == 0


def test_report_index_rejects_unknown_types_sealed_and_nondict(tmp_path):
    value = {"split": "dev"}
    (tmp_path / "anything.json").write_text(json.dumps(value))
    (tmp_path / "report.json").write_text("[]")
    (tmp_path / "comparison.json").write_text(json.dumps(value))
    sealed = tmp_path / "test"
    sealed.mkdir()
    (sealed / "report.json").write_text(json.dumps(value))
    assert evaluation_index(tmp_path) == {}
