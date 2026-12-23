"""Delivery boundaries use temporary folders and explicit synthetic fixtures."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from loanreview.security.redaction import redact
from scripts.check_forbidden import check, load_terms
from scripts.demo_workspace import MARKER, create, reset
from scripts.offline_acceptance import plan
from scripts.probe_workswarm import probe


def test_redact_nested_credentials_without_losing_safe_values():
    """RT-R2.2: recursively mask credentials, including cycles and opaque objects."""
    value = {
        "name": "示例",
        "nested": [{"api_key": "synthetic-key", "token_count": 12, "status": "done"}],
        "detail": "Bearer synthetic-bearer; API_KEY=synthetic-key https://user:synthetic-pass@local/",
        "amount": 10,
    }
    result = redact(value, ["synthetic-key"])
    assert result["name"] == "示例" and result["amount"] == 10
    assert result["nested"] == [{"api_key": "***", "token_count": "***", "status": "done"}]
    assert all(secret not in json.dumps(result) for secret in ("synthetic-key", "synthetic-bearer", "synthetic-pass"))
    value["cycle"] = value
    assert redact(value)["cycle"] == "***"
    assert value["nested"][0]["api_key"] == "synthetic-key"


def test_forbidden_missing_list_and_staged_content(tmp_path: Path):
    """RT-R2.1: require private list and scan index content without echoing matched phrases."""
    with pytest.raises(ValueError, match="未配置"):
        load_terms(tmp_path / "missing.txt")
    terms = tmp_path / "private-terms.txt"
    terms.write_text("# synthetic fixture only\n演示禁止词\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    source = repo / "demo.txt"
    source.write_text("第一行\n演示禁止词\n")
    subprocess.run(["git", "add", "demo.txt"], cwd=repo, check=True)
    source.write_text("工作区改为其他文本\n")
    result = check(repo, terms)
    assert result["status"] == "blocked" and result["items"][0]["matches"] == [{"line": 2, "term_ids": [1]}]
    assert "演示禁止词" not in json.dumps(result, ensure_ascii=False)
    assert check(repo, terms, ["demo.txt"])["status"] == "text_scan_clean"
    (repo / "binary.bin").write_bytes(b"\0\xff")
    assert check(repo, terms, ["binary.bin"])["items"][0]["status"] == "binary_not_scanned"


def test_demo_reset_requires_manifest_and_preserves_other_state(tmp_path: Path, monkeypatch):
    """RT-R3.2: reset only owned demo children after exact manifest confirmation, never LR_HOME."""
    elsewhere = tmp_path / "important-lr-home"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_text("preserve")
    monkeypatch.setenv("LR_HOME", str(elsewhere))
    root = tmp_path / "repo"
    root.mkdir()
    manifest = create(root, "demo-local")
    target = Path(manifest["directory"])
    (target / "lr").mkdir()
    (target / "lr/review.db").write_bytes(b"synthetic fixture")
    assert reset(root, "demo-local", manifest["id"])["mode"] == "dry-run"
    assert (target / "lr/review.db").is_file()
    with pytest.raises(ValueError, match="不一致"):
        reset(root, "demo-local", "wrong-id", apply=True)
    (target / "foreign.txt").write_text("unknown")
    with pytest.raises(ValueError, match="未登记"):
        reset(root, "demo-local", manifest["id"], apply=True)
    (target / "foreign.txt").unlink()
    reset(root, "demo-local", manifest["id"], apply=True)
    assert list(target.iterdir()) == [target / MARKER]
    assert (elsewhere / "keep.txt").read_text() == "preserve"
    with pytest.raises(ValueError):
        reset(root, "../../important-lr-home", manifest["id"], apply=True)


def test_demo_symlinks_and_config_probe(tmp_path: Path):
    """RT-R3.2 RT-R2.2: refuse external symlinks; never read host config contents."""
    root = tmp_path / "repo"
    root.mkdir()
    manifest = create(root, "demo-safe")
    (Path(manifest["directory"]) / "lr").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="符号链接"):
        reset(root, "demo-safe", manifest["id"], apply=True)
    home = tmp_path / "fake-home"
    config = home / ".jiuwenswarm/config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("api_key: synthetic-never-read\n")
    result = probe(home, (tmp_path / "no-apps",))
    assert result["config_values_read"] is False
    assert result["configuration_locations"][0]["config_present"] is True
    assert "synthetic-never-read" not in json.dumps(result)


def test_acceptance_plan_offline_and_no_sealed_split(tmp_path: Path):
    """RT-R5.1: command plan stays local and cannot generate the sealed split."""
    commands = plan(tmp_path / "evidence", prepare_data=True)
    assert [args[args.index("--split") + 1] for _, args in commands if "--split" in args] == ["dev", "evolution", "dev"]
    assert all(args[0] == sys.executable for _, args in commands)
    assert not any("pip" in args or "sync" in args for _, args in commands)
    assert any(name == "generate-v2" and "datagen.build" in args and "data/v2" in args for name, args in commands)
    defaults = dict(plan(tmp_path / "evidence"))
    assert "scripts/check_generation.py" in defaults["v2-generation"]
    assert "tests/evals/test_result_graders.py" in defaults["static-graders"]
    prepared = dict(commands)
    assert "--rebuild-compare" in prepared["verify-v2-generation"]
    assert "--hashes" in prepared["v2-generation"] and "--hashes" not in defaults["v2-generation"]


def test_acceptance_keeps_active_interpreter_without_resolving_symlink(tmp_path, monkeypatch):
    from scripts import offline_acceptance
    executable = str(tmp_path / "isolated-0.1.22/bin/python")
    monkeypatch.setattr(sys, "executable", executable)
    assert all(command[0] == executable for _, command in offline_acceptance.plan(tmp_path / "out"))


def test_acceptance_forces_both_model_switches_off(tmp_path, monkeypatch):
    from scripts import offline_acceptance

    root = tmp_path / "repository"
    (root / "data/dev/dev-001").mkdir(parents=True)
    (root / "uv.lock").write_text("synthetic lock fixture")
    monkeypatch.setattr(offline_acceptance, "ROOT", root)
    monkeypatch.setattr(offline_acceptance, "plan", lambda *a, **k: [("offline-fixture", ["never-executed"])])
    monkeypatch.setenv("LR_TOOL_MODELS_ENABLED", "true")
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LR_MODEL_JUDGE__API_KEY", "synthetic-never-used")

    def capture(command, *, env, **kwargs):
        assert env["LLM_ENABLED"] == env["LR_TOOL_MODELS_ENABLED"] == "false"
        assert env["OCR_BACKEND"] == "none"
        assert "LR_MODEL_JUDGE__API_KEY" not in env
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subprocess, "run", capture)
    result = offline_acceptance.run(tmp_path / "evidence")
    assert result["status"] == "local_checks_passed" and result["model_requests_enabled"] is False
