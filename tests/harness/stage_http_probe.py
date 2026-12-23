"""Test-only real HTTP server; pauses after first dispatch identity lookup."""

import inspect
import sys
import time
from pathlib import Path

import uvicorn

from loanreview.config import Settings
from loanreview.mcp_server import agent_server
from loanreview.mcp_server.app import build_http_app
from loanreview.store.repository import Repository

root, port = Path(sys.argv[1]), int(sys.argv[2])
repo = Repository(Settings(_env_file=None, var_dir=root, db_url=f"sqlite:///{root}/stage.db"))
original = agent_server.resolve_agent_token


def paused(repo, token):
    result = original(repo, token)
    caller = inspect.currentframe().f_back
    if caller.f_code.co_name == "dispatch" and (root / "pause").exists() and not (root / "resolved").exists():
        (root / "resolved").touch()
        deadline = time.monotonic() + 10
        while not (root / "release").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
    return result


agent_server.resolve_agent_token = paused
uvicorn.run(build_http_app(repo), host="127.0.0.1", port=port, access_log=False, log_level="error")
