"""Bootstrap tests use tiny hand-written trees; no install, dotenv or model calls."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.run_local import launch_command


def source_tree(tmp_path):
    root = tmp_path / "unpacked-source"
    (root / "src/loanreview").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "src/loanreview/__init__.py").write_text("")
    shutil.copyfile(Path(__file__).parents[2] / "scripts/run_local.py", root / "scripts/run_local.py")
    (root / "src/loanreview/probe.py").write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "print(json.dumps({'cwd':str(Path.cwd()),'file':__file__,'args':sys.argv[1:]}))\n"
        "raise SystemExit(7 if '--fail' in sys.argv else 0)\n"
    )
    return root


@pytest.mark.parametrize("failure", [False, True])
def test_source_launcher_works_from_unrelated_cwd_without_editable_install(tmp_path, failure):
    root = source_tree(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    environment = {**os.environ, "PYTHONPATH": ""}
    result = subprocess.run([sys.executable, str(root / "scripts/run_local.py"),
        "-m", "loanreview.probe", *( ["--fail"] if failure else ["input.pdf"] )],
        cwd=elsewhere, env=environment, capture_output=True, text=True, check=False)
    assert result.returncode == (7 if failure else 0)
    observed = json.loads(result.stdout)
    assert Path(observed["cwd"]) == root.resolve()
    assert Path(observed["file"]).is_relative_to(root.resolve())
    assert observed["args"] == (["--fail"] if failure else ["input.pdf"])


def test_launch_paths_and_local_interpreter_are_explicit(tmp_path, monkeypatch):
    root = source_tree(tmp_path)
    interpreter = root / ".venv/bin/python"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("synthetic interpreter marker; not executed")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "existing-import-root"))
    monkeypatch.setattr(sys, "prefix", sys.base_prefix)
    command, environment = launch_command(root, ["-m", "scripts.check_skills"])
    assert command == [str(interpreter.resolve()), "-m", "scripts.check_skills"]
    assert environment["PYTHONPATH"].split(os.pathsep) == [
        str(root.resolve() / "src"), str(root.resolve()), str(tmp_path / "existing-import-root")]
    assert os.environ["PYTHONPATH"] == str(tmp_path / "existing-import-root")


def test_launcher_keeps_explicit_active_environment_over_old_checkout_venv(tmp_path, monkeypatch):
    root = source_tree(tmp_path)
    old = root / ".venv/bin/python"
    old.parent.mkdir(parents=True)
    old.write_text("older SDK environment; never execute")
    active = str(tmp_path / "verified-sdk/bin/python")
    monkeypatch.setattr(sys, "executable", active)
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "verified-sdk"))
    monkeypatch.setattr(sys, "base_prefix", str(tmp_path / "system-python"))
    command, _ = launch_command(root, ["-m", "loanreview.probe"])
    assert command[0] == active


def test_launcher_does_not_read_dotenv_or_install(tmp_path, monkeypatch):
    root = source_tree(tmp_path)
    (root / ".env").write_text("DO_NOT_OPEN=synthetic\n")

    def forbidden(*args, **kwargs):
        raise AssertionError("bootstrap must not read configuration or install packages")

    monkeypatch.setattr(Path, "read_text", forbidden)
    command, _ = launch_command(root, ["-m", "loanreview.probe"])
    assert command[-2:] == ["-m", "loanreview.probe"]


@pytest.mark.parametrize("arguments", [[], ["-m"], ["-c", "pass"], ["-m", "../escape"], ["script.py"]])
def test_launcher_requires_an_explicit_module(tmp_path, arguments):
    with pytest.raises(ValueError, match="用法"):
        launch_command(source_tree(tmp_path), arguments)


def test_source_launcher_main_forwards_without_printing_environment(tmp_path, monkeypatch, capsys):
    root = source_tree(tmp_path)
    spec = importlib.util.spec_from_file_location("isolated_bootstrap", root / "scripts/run_local.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    observed = {}

    def run(command, **kwargs):
        observed.update(command=command, **kwargs)
        return subprocess.CompletedProcess(command, 3)

    monkeypatch.setenv("SYNTHETIC_SECRET", "not-for-logs")
    monkeypatch.setattr(module.subprocess, "run", run)
    assert module.main(["-m", "loanreview.probe"]) == 3
    assert observed["cwd"] == root.resolve() and observed["env"]["SYNTHETIC_SECRET"] == "not-for-logs"
    assert capsys.readouterr().out == ""
