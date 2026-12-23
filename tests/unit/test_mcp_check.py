"""RT-R1.1: setup inspection performs no model or global installation actions."""

from pathlib import Path

from loanreview.config import Settings
from loanreview.mcp_server.__main__ import check_configuration
from scripts.print_mcp_config import snippet


def test_offline_configuration_checks_contracts_without_model_keys(tmp_path):
    roots = tmp_path / "materials"
    roots.mkdir()
    config = Settings(_env_file=None, lr_home=tmp_path / "state", lr_allowed_roots=str(roots), llm_enabled=False)
    result = check_configuration(config)
    assert result["ok"] and result["checks"]["tool_contracts_25"]
    assert not result["models"]["judge_configured"]
    assert "api_key" not in str(result).lower()
    assert not list((tmp_path / "state").iterdir())


def test_invalid_material_root_is_reported_and_config_contains_no_secrets(tmp_path):
    config = Settings(_env_file=None, lr_home=tmp_path / "state", lr_allowed_roots=str(tmp_path / "missing"))
    assert not check_configuration(config)["ok"]
    payload = snippet(role="doc_clerk", case_path=str(tmp_path))
    assert Path(payload["mcp"]["servers"]["lr"]["command"]).is_absolute()
    assert payload["permissions"]["tools"]["mcp_lr_report_finalize"] == "ask"
    assert "API_KEY" not in str(payload)
