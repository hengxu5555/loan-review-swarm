"""Read-only installation probe. Never open user config files or credential values."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import shutil
from pathlib import Path


def probe(home: Path | None = None, applications: tuple[Path, ...] | None = None) -> dict:
    home = home or Path.home()
    applications = applications or (Path("/Applications"), home / "Applications")
    apps = sorted(
        str(path)
        for base in applications
        if base.is_dir()
        for path in base.iterdir()
        if path.suffix == ".app" and any(name in path.name.lower() for name in ("workswarm", "jiuwen"))
    )
    commands = {name: shutil.which(name) is not None for name in ("workswarm", "jiuwenswarm")}
    candidates = [
        home / ".jiuwenswarm",
        home / ".workswarm",
        home / ".config/workswarm",
        home / "Library/Application Support/WorkSwarm",
    ]
    configs = [
        {
            "directory": str(path),
            "exists": path.is_dir(),
            "config_present": any(
                (path / filename).is_file() for filename in ("config.yaml", "config.yml", "config.json")
            ),
        }
        for path in candidates
    ]
    try:
        sdk = importlib.metadata.version("openjiuwen")
    except importlib.metadata.PackageNotFoundError:
        sdk = None
    found = bool(apps or any(commands.values()))
    return {
        "status": "installation_detected_not_validated" if found else "not_detected_in_checked_locations",
        "applications": apps,
        "commands": commands,
        "configuration_locations": configs,
        "sdk_version": sdk,
        "config_values_read": False,
        "global_writes": False,
        "native_confirmation_verified": False,
        "limitations": [
            "只检查已列应用目录、PATH命令和配置路径存在性，不等于全盘安装普查。",
            "SDK权限结构可以核对，不能代替WorkSwarm宿主配置或真实确认侧信道验收。",
            "通用stdio没有可信确认桥，decision_record/policy_activate/report_finalize继续拒绝。",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    text = json.dumps(probe(), ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
