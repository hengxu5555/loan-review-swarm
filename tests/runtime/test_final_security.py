"""FIN-T02/03/04: isolated source scans, offline CI, and honest specification status."""

import json
import subprocess
from hashlib import sha256
from pathlib import Path

import pytest
import yaml

from scripts import check_forbidden

ROOT = Path(__file__).resolve().parents[2]


def repository(tmp_path: Path) -> Path:
    root = tmp_path / "repository"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def stage(root: Path, *files: str) -> None:
    subprocess.run(["git", "add", "--", *files], cwd=root, check=True)


def test_forbidden_private_terms_must_remain_outside_index(tmp_path):
    root = repository(tmp_path)
    terms = root / "forbidden_terms.txt"
    terms.write_text("合成禁用词\n")
    stage(root, terms.name)
    with pytest.raises(ValueError, match=r"词表.*入库"):
        check_forbidden.check(root, terms)


def test_forbidden_does_not_open_env_sealed_or_runtime_material(tmp_path, monkeypatch):
    root = repository(tmp_path)
    terms = tmp_path / "terms.txt"
    terms.write_text("合成禁用词\n")
    private = [".env", "nested/.env.local", "data/test/case.json", "data/v2/test/case.json", "var/run.json"]
    for name in private:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("合成禁用词")
    original = Path.read_bytes

    def protected(path):
        assert path.relative_to(root).as_posix() not in private
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", protected)
    result = check_forbidden.check(root, terms, private)
    assert result["status"] == "not_verified"
    assert all(item["status"] == "excluded" for item in result["items"])
    assert result["scanned_count"] == 0


def test_forbidden_rejects_symlink_ancestor_and_path_escape(tmp_path):
    root = repository(tmp_path)
    terms = tmp_path / "terms.txt"
    terms.write_text("合成禁用词\n")
    inside = root / "real"
    inside.mkdir()
    (inside / "safe.md").write_text("synthetic")
    (root / "alias").symlink_to(inside, target_is_directory=True)
    for name in ("alias/safe.md", "../terms.txt"):
        with pytest.raises(ValueError):
            check_forbidden.check(root, terms, [name])


def test_forbidden_tracked_mode_scans_worktree_without_changing_index(tmp_path):
    root = repository(tmp_path)
    terms = tmp_path / "terms.txt"
    terms.write_text("合成禁用词\n")
    source = root / "source.py"
    source.write_text("safe = True\n")
    stage(root, source.name)
    before = (root / ".git/index").read_bytes()
    source.write_text("# 合成禁用词\n")
    assert check_forbidden.check(root, terms)["status"] == "text_scan_clean"
    result = check_forbidden.check(root, terms, tracked=True)
    assert result["status"] == "blocked"
    assert result["selection"] == "tracked_worktree"
    assert (root / ".git/index").read_bytes() == before
    assert "合成禁用词" not in json.dumps(result, ensure_ascii=False)


def test_secret_scanner_reads_staged_bytes_and_does_not_emit_secret(tmp_path, monkeypatch):
    from scripts.check_secrets import check

    root = repository(tmp_path)
    source = root / "example.py"
    # Publicly recognizable synthetic detector input, assembled to avoid self-matches.
    token = "ghp_" + "A" * 36
    source.write_text(f'credential = "{token}"\n')
    stage(root, source.name)
    source.write_text("credential = None\n")

    def reject_network(*args, **kwargs):
        raise AssertionError("secret verification must stay offline")

    monkeypatch.setattr("requests.sessions.Session.request", reject_network)
    result = check(root)
    assert result["status"] == "blocked"
    assert result["findings_count"] >= 1
    assert result["network_verification"] is False
    assert token not in json.dumps(result)
    assert check(root, ["example.py"])["status"] == "text_scan_clean"


def test_secret_scanner_excludes_private_files_and_lists_binary(tmp_path, monkeypatch):
    from scripts.check_secrets import check

    root = repository(tmp_path)
    (root / ".env").write_text("never-read")
    (root / "image.png").write_bytes(b"\0\xff")
    (root / "safe.py").write_text("value = 1\n")
    original = Path.read_bytes

    def protected(path):
        assert path.name != ".env"
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", protected)
    result = check(root, [".env", "image.png", "safe.py"])
    assert result["status"] == "not_verified"
    assert [item["status"] for item in result["items"]] == ["excluded", "binary_not_scanned", "clean"]
    assert result["scanned_count"] == 1


def test_ci_disables_all_model_entry_points_and_checks_tracked_sources():
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    job = workflow["jobs"]["offline"]
    assert job["env"]["LR_TOOL_MODELS_ENABLED"] == "false"
    assert job["env"]["LLM_ENABLED"] == "false"
    assert job["env"]["OCR_BACKEND"] == "none"
    steps = "\n".join(step.get("run", "") for step in job["steps"])
    assert "scripts/check_secrets.py --tracked" in steps
    assert "--prepare-data" in steps
    assert "--execute" not in steps
    assert "data/test" not in steps


def test_gitignore_covers_private_list_env_and_nested_reports():
    samples = [".env", ".env.local", "forbidden_terms.txt", ".local/private-terms.txt", "var/runtime.json",
               "data/test/answer.json", "data/v2/test/answer.json", "evals/reports/dev/run/report.json"]
    result = subprocess.run(["git", "check-ignore", "--no-index", "--stdin"], input="\n".join(samples),
                            cwd=ROOT, text=True, capture_output=True, check=False)
    assert set(result.stdout.splitlines()) == set(samples)
    example = subprocess.run(["git", "check-ignore", "--no-index", ".env.example"], cwd=ROOT,
                             capture_output=True, check=False)
    assert example.returncode == 1


def test_final_spec_exists_and_preserves_task_ids_and_pending_external_evidence():
    folder = ROOT / "specs/80-final-demo"
    for name in ("plan.md", "requirements.md", "design.md", "tasks.md"):
        assert (folder / name).is_file()
    plan = (folder / "plan.md").read_text()
    tasks = (folder / "tasks.md").read_text()
    for task_id in ("FIN-T01", "FIN-T04", "FIN-T10", "FIN-T13", "FIN-T20", "FIN-T29", "FIN-T40", "FIN-T44"):
        assert task_id in plan and task_id in tasks
    for number in range(30, 37):
        assert f"FIN-T{number}" in tasks
    assert "项目细化" in tasks
    assert "待确认" in tasks and "私有词表" in tasks and "commit" in tasks
    assert "/Users/" not in (ROOT / "README.md").read_text()


def test_reviewed_secret_baseline_only_allows_same_value_in_same_file(tmp_path):
    from detect_secrets.core.scan import scan_file
    from detect_secrets.settings import default_settings

    from scripts.check_secrets import check

    root = repository(tmp_path)
    sample = "ghp_" + "B" * 36
    source = root / "fixture.py"
    source.write_text(f'credential = "{sample}"\n')
    assert check(root, [source.name])["status"] == "blocked"
    with default_settings():
        entries = [secret.json() for secret in scan_file(str(source))]
    for entry in entries:
        entry.pop("filename")
        entry.update(is_secret=False, is_verified=False, reason="synthetic_test_value",
                     line_sha256=sha256(source.read_text().strip().encode()).hexdigest())
    baseline = {"version": "1.5.0", "results": {"fixture.py": entries}}
    (root / ".secrets.baseline").write_text(json.dumps(baseline))
    result = check(root, [source.name])
    assert result["status"] == "text_scan_clean"
    assert result["reviewed_false_positive_count"] >= 1
    other = root / "other.py"
    other.write_text(source.read_text())
    assert check(root, [other.name])["status"] == "blocked"
    source.write_text(f'credential = "{sample[:-1]}9"\n')
    assert check(root, [source.name])["status"] == "blocked"


def test_secret_baseline_symlink_and_unreviewed_entries_are_rejected(tmp_path):
    from scripts.check_secrets import check

    root = repository(tmp_path)
    (root / "safe.py").write_text("value = 1\n")
    outside = tmp_path / "baseline.json"
    outside.write_text('{"version":"1.5.0","results":{}}')
    baseline = root / ".secrets.baseline"
    baseline.symlink_to(outside)
    with pytest.raises(ValueError):
        check(root, ["safe.py"])
    baseline.unlink()
    baseline.write_text(json.dumps({"version": "1.5.0", "results": {"safe.py": [{"is_secret": True}]}}))
    with pytest.raises(ValueError):
        check(root, ["safe.py"])
