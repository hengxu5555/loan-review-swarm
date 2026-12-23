"""MCP subprocesses inherit the caller's installed environment, never a stale repo venv."""

import importlib.metadata
import json
import subprocess
import sys
from pathlib import Path

import pytest

from loanreview.harness.mcp_proc import McpProcess, McpProcessError


def test_process_uses_current_interpreter_and_preserves_venv_symlink(tmp_path, monkeypatch):
    interpreter = tmp_path / "isolated environment" / "bin" / "python"
    interpreter.parent.mkdir(parents=True)
    interpreter.symlink_to(sys.executable)
    monkeypatch.setattr(sys, "executable", str(interpreter))
    process = McpProcess(tmp_path / "state", allowed_roots=[tmp_path])
    assert process.python == interpreter
    assert process.python != interpreter.resolve()


def test_child_sdk_version_matches_current_environment(tmp_path):
    process = McpProcess(tmp_path / "state", allowed_roots=[tmp_path])
    result = subprocess.run(
        [str(process.python), "-c", "import importlib.metadata as m,json,sys; "
         "print(json.dumps({'sdk':m.version('openjiuwen'),'python':sys.executable}))"],
        check=True, capture_output=True, text=True, timeout=10,
    )
    metadata = json.loads(result.stdout)
    assert metadata == {"sdk": importlib.metadata.version("openjiuwen"), "python": sys.executable}
    assert process.python == Path(sys.executable).absolute()


def test_invalid_current_interpreter_fails_without_repo_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "executable", str(tmp_path / "missing-python"))
    with pytest.raises(McpProcessError, match="当前 Python"):
        McpProcess(tmp_path / "state", allowed_roots=[tmp_path])
    assert not (tmp_path / "state").exists()
