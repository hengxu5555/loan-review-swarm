"""A host and its MCP process must serialize the complete case tool operation."""

import os
import subprocess
import sys
from pathlib import Path

from loanreview.config import Settings
from loanreview.mcp_server.agent_service import _lock
from loanreview.store.repository import Repository


def test_same_case_tool_lock_is_shared_between_processes(tmp_path):
    repo = Repository(Settings(_env_file=None, db_url=f"sqlite:///{tmp_path}/case.db", var_dir=tmp_path))
    script = """
import sys
from pathlib import Path
from loanreview.config import Settings
from loanreview.store.repository import Repository
from loanreview.mcp_server.agent_service import _lock
repo = Repository(Settings(_env_file=None, db_url=sys.argv[1], var_dir=Path(sys.argv[2])))
print('ready', flush=True)
with _lock(repo, sys.argv[3]):
    Path(sys.argv[4]).write_text('entered')
"""
    target = tmp_path / "entered.txt"
    other_target = tmp_path / "other.txt"
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")}
    child = None
    try:
        with _lock(repo, "same-case"):
            child = subprocess.Popen(
                [sys.executable, "-c", script, str(repo.engine.url), str(tmp_path), "same-case", str(target)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
            )
            assert child.stdout.readline().strip() == "ready"
            # A different case remains usable while the first case is busy.
            other = subprocess.run(
                [sys.executable, "-c", script, str(repo.engine.url), str(tmp_path), "other-case", str(other_target)],
                capture_output=True, text=True, timeout=10, env=env,
            )
            assert other.returncode == 0, other.stderr
            assert other_target.read_text() == "entered"
            assert not target.exists(), "same-case MCP process entered while the host still holds the lock"
        output, error = child.communicate(timeout=10)
        assert child.returncode == 0, (output, error)
        assert target.read_text() == "entered"
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            child.communicate(timeout=10)


def test_killed_mcp_process_releases_case_gate(tmp_path):
    repo = Repository(Settings(_env_file=None, db_url=f"sqlite:///{tmp_path}/case.db", var_dir=tmp_path))
    script = """
import sys
from pathlib import Path
from loanreview.config import Settings
from loanreview.store.repository import Repository
from loanreview.mcp_server.agent_service import _lock
repo = Repository(Settings(_env_file=None, db_url=sys.argv[1], var_dir=Path(sys.argv[2])))
with _lock(repo, 'cancelled-case'):
    print('entered', flush=True)
    sys.stdin.read()
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")}
    child = subprocess.Popen(
        [sys.executable, "-c", script, str(repo.engine.url), str(tmp_path)],
        stdout=subprocess.PIPE, stdin=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
    )
    try:
        assert child.stdout.readline().strip() == "entered"
        child.kill()
        child.communicate(timeout=10)
        # OS lock must release on cancellation without deleting the lock inode.
        with _lock(repo, "cancelled-case"), _lock(repo, "cancelled-case"):
            assert child.returncode is not None
    finally:
        if child.poll() is None:
            child.kill()
            child.communicate(timeout=10)
