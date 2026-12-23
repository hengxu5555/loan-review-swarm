"""FIN-T21–29: authorization is separate from no-secret planning."""

import json
from pathlib import Path

import pytest

from evals import campaign


def config():
    alias = {
        "provider": "OpenAI",
        "api_base": "https://example.invalid/v1",
        "model": "candidate-model",
        "api_key_env": "LR_OFFLINE_TEST_KEY",
    }
    return {
        "candidates": [
            {"id": key, "aliases": dict.fromkeys(("main", "reader", "judge", "vlm"), alias)} for key in ("a", "b")
        ],
        "token_budget": 1000,
        "case_timeout_s": 30,
    }


def test_plan_does_not_read_credentials_or_load_settings(monkeypatch):
    monkeypatch.setattr(campaign, "runtime_settings", lambda *a: pytest.fail("planning loaded secrets"))
    plan = campaign.build_plan(
        campaign.CampaignConfig.model_validate(config()), ["matrix", "dev20", "roles", "repeats", "scans"]
    )
    assert plan["execution"] == "not_run"
    assert plan["scan_pages"] == 57
    assert sum(job["profile"] == "matrix" for job in plan["jobs"]) == 2
    assert next(job for job in plan["jobs"] if job["profile"] == "matrix")["repeat"] == 2
    assert sum(job["profile"] == "roles" for job in plan["jobs"]) == 6
    assert len(next(job for job in plan["jobs"] if job["profile"] == "dev20")["cases"]) == 20
    assert "api_key" not in json.dumps(plan).replace("api_key_env", "")
    assert plan["metrics"] is None


def test_plaintext_key_and_sealed_path_rejected():
    value = config()
    value["candidates"][0]["aliases"]["main"] = {
        **value["candidates"][0]["aliases"]["main"],
        "api_key": "never-accepted",
    }
    with pytest.raises(ValueError):
        campaign.CampaignConfig.model_validate(value)
    with pytest.raises(ValueError):
        campaign.build_plan(campaign.CampaignConfig.model_validate(config()), ["dev20"], Path("data/test"))


async def test_wrong_authorization_never_reads_keys_or_runs(tmp_path, monkeypatch):
    value = campaign.CampaignConfig.model_validate(config())
    plan = campaign.build_plan(value, ["matrix"])
    monkeypatch.setattr(campaign, "runtime_settings", lambda *a: pytest.fail("unauthorized secret access"))
    with pytest.raises(ValueError, match="指纹"):
        await campaign.execute_plan(value, plan, approve_sha256="wrong", out_dir=tmp_path)
    assert not list(tmp_path.iterdir())


def test_validator_does_not_promote_partial_or_fake_reports():
    job = {"kind": "cases", "cases": ["dev-001"], "repeat": 2}
    report = {
        "execution": "actual_sdk",
        "cases": [
            {
                "case_id": "dev-001",
                "repeat": 1,
                "run": {"status": "completed", "model_executed": True, "tokens_in": 0, "tokens_out": 0},
                "metrics": {},
            }
        ],
    }
    result = campaign.validate_report(job, report)
    assert not result["passed"] and result["unobserved"]
    assert result["finalized_runs"] == 0


def test_missing_candidate_key_reports_alias_names_only(monkeypatch):
    monkeypatch.delenv("LR_OFFLINE_TEST_KEY", raising=False)
    with pytest.raises(ValueError) as error:
        campaign.runtime_settings(campaign.CampaignConfig.model_validate(config()), "a")
    assert "main" in str(error.value) and "api_key=" not in str(error.value)


def test_policy_ablation_changes_only_promotion_authorization():
    from evals.evolution_agents import evaluation_officer
    from loanreview.schemas.evaluation import OfficerAnswer

    truth = {
        "synthetic": True,
        "officer_answers": [
            {
                "check_id": "C-USE-002",
                "action": "OVERRIDE_PASS",
                "comment": "synthetic",
                "promote_to_policy": True,
                "all_subjects": True,
            }
        ],
    }
    officer = evaluation_officer(truth, lambda: {}, policy_learning=False)
    assert officer.answers[0].action == OfficerAnswer.model_validate(truth["officer_answers"][0]).action
    assert not officer.answers[0].promote_to_policy
    assert truth["officer_answers"][0]["promote_to_policy"] is True


async def test_no_policy_officer_rejects_activation():
    from evals.evolution_agents import evaluation_officer
    from loanreview.harness.officer import Interaction

    officer = evaluation_officer({"synthetic": True}, lambda: {}, policy_learning=False)
    answer = await officer.confirm(Interaction("activation", "call", "mcp_lr_policy_activate", {}))
    assert not answer.approved


async def test_tampered_job_with_original_fingerprint_rejected(tmp_path, monkeypatch):
    value = campaign.CampaignConfig.model_validate(config())
    plan = campaign.build_plan(value, ["matrix"])
    approved = plan["plan_sha256"]
    plan["jobs"][0]["repeat"] = 100
    monkeypatch.setattr(campaign, "runtime_settings", lambda *a: pytest.fail("read secrets"))
    with pytest.raises(ValueError, match="指纹"):
        await campaign.execute_plan(value, plan, approve_sha256=approved, out_dir=tmp_path)


def test_cli_invalid_plaintext_secret_never_echoed(tmp_path, monkeypatch, capsys):
    value = config()
    value["candidates"][0]["aliases"]["main"] = {
        **value["candidates"][0]["aliases"]["main"],
        "api_key": "SYNTHETIC_MUST_NOT_ECHO",
    }
    path = tmp_path / "public.json"
    path.write_text(json.dumps(value))
    monkeypatch.setattr("sys.argv", ["campaign", "--config", str(path)])
    assert campaign.main() == 2
    captured = capsys.readouterr()
    assert "SYNTHETIC_MUST_NOT_ECHO" not in captured.out + captured.err


async def test_authorized_campaign_dispatches_real_entry_contracts_without_claiming_mock_success(tmp_path, monkeypatch):
    from evals import evolution_agents, run, run_agent, scans
    from loanreview.harness.settings import ModelAlias, Settings

    alias = ModelAlias(api_base="http://127.0.0.1:1/v1", api_key="offline-fixture", model="offline")
    settings = Settings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias)
    monkeypatch.setattr(campaign, "runtime_settings", lambda *args: settings)
    invoked = []

    def result(kind, kwargs):
        invoked.append((kind, kwargs))
        folder = kwargs["out_dir"]
        folder.mkdir(parents=True)
        report = {
            "scope": f"{kwargs.get('mode', kind)}-v2",
            "execution": "not_run",
            "cases": [],
            "summary": {},
            "gate": {"passed": False, "failures": [], "unobserved": ["explicit test substitute"]},
        }
        path = folder / "report.json"
        path.write_text(json.dumps(report))
        return path, report

    async def cases(**kwargs):
        return result("cases", kwargs)

    async def role(role_id, **kwargs):
        return result(role_id, kwargs)

    async def evolution(**kwargs):
        return result("evolution", kwargs)

    monkeypatch.setattr(run, "evaluate_cases", cases)
    monkeypatch.setattr(run_agent, "evaluate_agent", role)
    monkeypatch.setattr(evolution_agents, "evaluate_evolution", evolution)
    monkeypatch.setattr(scans, "evaluate_scans", lambda **kwargs: result("scans", kwargs))
    value = campaign.CampaignConfig.model_validate(config())
    plan = campaign.build_plan(value, list(campaign.PROFILES))
    output = await campaign.execute_plan(value, plan, approve_sha256=plan["plan_sha256"], out_dir=tmp_path)
    assert len(invoked) == len(plan["jobs"]) == 20
    assert all(options["execute_models"] for _, options in invoked)
    assert {options["policy_learning"] for kind, options in invoked if kind == "evolution"} == {False, True}
    assert {options["settings"].flow_sequential_roles for kind, options in invoked if kind == "cases"} == {False, True}
    assert not output["passed"]
    assert Path(output["report_path"]).with_suffix(".md").is_file()


def test_single_context_ablation_has_own_mode_and_same_main_model():
    plan = campaign.build_plan(campaign.CampaignConfig.model_validate(config()), ["ablation"])
    pair = [job for job in plan["jobs"] if job.get("reader_to_main")]
    assert {job["mode"] for job in pair} == {"team", "single-context"}
    assert all(job["expected_models"]["main"] == job["expected_models"]["reader"] for job in pair)
    report = {"execution": "not_run", "scope": "flow-v2", "cases": []}
    assert "报告编排类型与授权任务不一致" in campaign.validate_report(pair[1], report)["failures"]
