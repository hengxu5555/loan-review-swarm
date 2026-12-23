"""Print a scoped stdio template; never edit WorkSwarm or expose credentials."""

from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from loanreview.harness.roles import ROLE_IDS

ROOT = Path(__file__).resolve().parents[1]


def snippet(*, role: str = "<ROLE>", case_path: str = "<MATERIALS>") -> dict:
    if role != "<ROLE>" and role not in ROLE_IDS:
        raise ValueError("无效角色")
    return {
        "mcp": {
            "servers": {
                "lr": {
                    "command": str(ROOT / ".venv/bin/python"),
                    "args": [
                        "-m",
                        "loanreview.mcp_server",
                        "--transport",
                        "stdio",
                        "--role",
                        role,
                        "--case-path",
                        case_path,
                    ],
                    "env": {
                        "PYTHONPATH": str(ROOT / "src"),
                        "LR_HOME": str(ROOT / "var/lr"),
                        "LR_ALLOWED_ROOTS": ":".join(str(ROOT / "data" / split) for split in ("dev", "evolution")),
                    },
                }
            }
        },
        "permissions": {
            "enabled": True,
            "schema": "tiered_policy",
            "tools": {
                **{f"mcp_lr_{name}": "ask" for name in ("decision_record", "policy_activate", "report_finalize")},
                **dict.fromkeys(("bash", "code", "write_file", "edit_file"), "deny"),
            },
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=ROLE_IDS)
    parser.add_argument("--case-path", type=Path)
    args = parser.parse_args()
    print("# 待WorkSwarm实机联调的单角色stdio模板；不能当作六角色一键安装配置。")
    print("# 三项ask仍需可信宿主确认桥；通用stdio仅弹窗不足以签发服务端凭据，默认拒绝执行。")
    print(
        yaml.safe_dump(
            snippet(
                role=args.role or "<ROLE>", case_path=str(args.case_path.resolve()) if args.case_path else "<MATERIALS>"
            ),
            allow_unicode=True,
            sort_keys=False,
        )
    )


if __name__ == "__main__":
    main()
