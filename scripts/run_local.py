"""Launch a source ZIP/checkout module without relying on editable-install .pth.

Usage: python /path/to/source/scripts/run_local.py -m loanreview.mcp_server --check
The child starts in the source root; relative arguments are relative to that root.
An explicitly active virtual environment takes precedence. When launched by a
system interpreter, an existing local .venv is preferred. This launcher neither installs dependencies
nor reads dotenv/configuration files; the selected application owns its config.
This is a source-tree launcher, not wheel deployment: external role cards,
Skills, flows and evaluation resources must remain alongside the source tree.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

USAGE = "用法：python /源码根/scripts/run_local.py -m 模块 [参数]（相对路径以源码根为准）"


def launch_command(root: Path, arguments: list[str]) -> tuple[list[str], dict[str, str]]:
    """Build the explicit source import path without altering global configuration."""
    if len(arguments) < 2 or arguments[0] != "-m" or not re.fullmatch(
        r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", arguments[1]
    ):
        raise ValueError(USAGE)
    root = root.resolve()
    if not (root / "src/loanreview").is_dir():
        raise ValueError("找不到当前源码包的 src/loanreview；请使用源码包内 scripts/run_local.py")
    candidates = (root / ".venv/bin/python", root / ".venv/Scripts/python.exe")
    interpreter = (
        Path(sys.executable) if sys.prefix != sys.base_prefix
        else next((path for path in candidates if path.is_file()), Path(sys.executable))
    )
    environment = os.environ.copy()
    paths = [str(root / "src"), str(root)]
    paths.extend(path for path in environment.get("PYTHONPATH", "").split(os.pathsep)
                 if path and path not in paths)
    environment["PYTHONPATH"] = os.pathsep.join(paths)
    return [str(interpreter), *arguments], environment


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    root = Path(__file__).resolve().parents[1]
    try:
        command, environment = launch_command(root, arguments)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    try:
        return subprocess.run(command, cwd=root, env=environment, check=False).returncode
    except KeyboardInterrupt:
        return 130
    except OSError:
        print("无法启动本地 Python；请先为源码包准备可用的 Python 3.11 环境与项目依赖。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
