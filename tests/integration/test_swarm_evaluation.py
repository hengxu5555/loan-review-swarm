"""Evaluation infrastructure tests with a fake SDK, never model-quality claims."""

import pytest
from pydantic import SecretStr

from evals import swarm_runner
from loanreview.config import Settings
from loanreview.store.repository import Repository
from loanreview.swarm import runner
from tests.integration.test_swarm_runner import FakeSDK


async def test_unconfigured_or_test_split_rejected_before_reading_data(tmp_path):
    config = Settings(_env_file=None, var_dir=tmp_path)
    with pytest.raises(ValueError, match="完整模型配置"):
        await swarm_runner.run(config, data_dir=tmp_path / "does-not-exist")
    with pytest.raises(ValueError, match="test保持封存"):
        await swarm_runner.run(config, split="test", data_dir=tmp_path / "does-not-exist")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("scenario", ["success", "start_failure"])
async def test_isolated_eval_records_swarm_and_fallback_separately(repository, tmp_path, monkeypatch, scenario):
    config = repository.settings.model_copy(update={
        "swarm_enabled": True, "llm_api_key": SecretStr("fake-model-key"),
        "llm_api_base": "http://127.0.0.1:1/v1", "llm_model_main": "fake-model",
    })

    def build(settings, case_id, run_id, control, tokens, on_event):
        return FakeSDK(Repository(settings), run_id, control, tokens, on_event, scenario)
    monkeypatch.setattr(runner, "build_session", build)
    target, report = await swarm_runner.run(config, output_dir=tmp_path / "reports")
    assert target.is_file()
    assert not repository.findings("dev-001")  # evaluation has its own database
    item = report["cases"][0]
    assert item["check_coverage"] == 1
    if scenario == "success":
        assert item["swarm_completed"] and not item["fallback"]
        assert report["summary"]["swarm_completed"] == 1
        assert report["summary"]["tokens_in"] == 40
        assert report["summary"]["swarm_only_metrics"]["tokens_out"] == 20
    else:
        assert not item["swarm_completed"] and item["fallback"]
        assert item["effective_mode"] == "pipeline"
        assert report["summary"]["fallback_count"] == 1
        assert report["summary"]["swarm_only_metrics"] is None
    assert not runner.RUNS


async def test_prior_invoice_use_fixture_survives_repository_import(tmp_path, monkeypatch):
    config = Settings(_env_file=None, var_dir=tmp_path, swarm_enabled=True,
                      llm_api_key=SecretStr("fake-model-key"), llm_api_base="http://127.0.0.1:1/v1",
                      llm_model_main="fake-model")

    def build(settings, case_id, run_id, control, tokens, on_event):
        return FakeSDK(Repository(settings), run_id, control, tokens, on_event, "start_failure")
    monkeypatch.setattr(runner, "build_session", build)
    _, report = await swarm_runner.run(config, output_dir=tmp_path / "reports", case_ids=("dev-018",))
    assert report["cases"][0]["checks"]["actual_checks"]["C-USE-006"] == "fail"
    assert report["summary"]["fallback_count"] == 1
