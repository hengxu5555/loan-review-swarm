"""Read-only native/Hub availability and optional local CLI validate. Never publish."""

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path

from ecosystem.validate import NAMES, validate
from scripts.probe_workswarm import probe

ROOT = Path(__file__).resolve().parents[2]


def inspect(*, execute=False):
    command = shutil.which("agentichub")
    result = {
        "profile": "native_asset_validation",
        "native_host": probe(),
        "local_package_errors": validate(ROOT),
        "agentichub_available": command is not None,
        "hub_published": False,
        "native_installation_run": False,
        "cli_results": [],
        "status": "not_run" if command else "not_installed",
    }
    if command and execute:
        env = {key: value for key, value in os.environ.items() if key in {"PATH", "HOME", "SYSTEMROOT", "TMPDIR"}}
        for name in sorted(NAMES):
            try:
                process = subprocess.run(
                    [command, "validate", str(ROOT / "ecosystem/assets" / name)],
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                    timeout=90,
                    check=False,
                )
                code = process.returncode
            except (OSError, subprocess.TimeoutExpired):
                code = None
            # Do not echo potentially sensitive third-party CLI diagnostics.
            result["cli_results"].append(
                {"asset": name, "exit_code": code, "status": "passed" if code == 0 else "failed_or_unavailable"}
            )
        result["status"] = (
            "cli_validated" if all(row["exit_code"] == 0 for row in result["cli_results"]) else "cli_failed"
        )
    result["limitations"] = [
        "CLI validate不等于JiuwenSwarm原生安装或真实模型运行。",
        "未安装时不自动下载/登录；/teamskills validate需在实际宿主中由负责人执行。",
    ]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", help="Run only agentichub validate if already installed")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError("Keep previous evidence; choose a new output path")
    report = inspect(execute=args.execute)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "published": False, "native_installation_run": False}))
    raise SystemExit(0 if report["status"] == "cli_validated" else 2)
