"""Preview/install the seven current packages into an explicitly chosen workspace."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

from loanreview.harness.roles import REPO, load_all
from scripts.build_swarm_skill import check
from scripts.check_skills import lint


def package_names(root: Path = REPO) -> list[str]:
    return [card.skills[0] for card in load_all(root / "agents/roles").values()] + ["loan-disbursement-review"]


def backup_path(path: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return path.with_name(f"{path.name}.bak-{stamp}-{uuid.uuid4().hex[:8]}")


def reject_symlinks(path: Path) -> None:
    # Do not resolve first: that would erase a linked ancestor before checking it.
    # Include nonexistent descendants, whose existing ancestor may still be a link.
    for candidate in (path, *path.parents):
        if candidate.is_symlink():
            raise ValueError(f"不接受符号链接路径或祖先目录：{candidate}")
    if path.is_dir() and any(child.is_symlink() for child in path.rglob("*")):
        raise ValueError(f"目录中含符号链接：{path}")


def install(root: Path, destination: Path, *, apply: bool = False) -> dict:
    """destination is a workspace, containing skills/ and skills-visibility.json."""
    root = root.absolute()
    destination = destination.expanduser().absolute()
    errors = lint(root) + check(
        root / "agents/roles", root / "agents/protocol.md", root / "skills/loan-disbursement-review"
    )
    if errors:
        raise ValueError("安装前校验失败：\n" + "\n".join(errors))
    reject_symlinks(destination)
    if destination.resolve().is_relative_to((root / "skills").resolve()):
        raise ValueError("安装目标不能放在仓库 Skill 源目录内")
    names = package_names(root)
    for name in names:
        reject_symlinks(root / "skills" / name)
    plan = {
        "mode": "apply" if apply else "dry-run",
        "workspace": str(destination),
        "packages": names,
        "replacing": [name for name in names if (destination / "skills" / name).exists()],
        "backups": [],
        "limitations": ["仅复制当前七包，不安装 WorkSwarm，不改 MCP 配置，不证明桌面端已可用。"],
    }
    if not apply:
        return plan
    destination.mkdir(parents=True, exist_ok=True)
    skills = destination / "skills"
    skills.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".skill-stage-", dir=destination) as temporary:
        staged = Path(temporary)
        for name in names:
            shutil.copytree(root / "skills" / name, staged / name)
        for name in names:
            target = skills / name
            if target.exists():
                backup = backup_path(target)
                target.rename(backup)
                plan["backups"].append(str(backup))
            (staged / name).rename(target)
        visibility = destination / "skills-visibility.json"
        if visibility.exists():
            backup = backup_path(visibility)
            shutil.copy2(visibility, backup)
            plan["backups"].append(str(backup))
        visibility.write_text(json.dumps({"allow": names, "deny": []}, ensure_ascii=False, indent=2) + "\n")
    return plan


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO)
    parser.add_argument("--destination", type=Path, help="目标工作区；内容写到其 skills/ 子目录")
    parser.add_argument("--apply", action="store_true", help="实际复制；必须显式提供 --destination")
    args = parser.parse_args()
    if args.apply and args.destination is None:
        parser.error("--apply 必须同时给出 --destination；默认只预览")
    destination = args.destination or Path(os.environ.get("JIUWENSWARM_HOME", "~/.jiuwenswarm")) / "agent/workspace"
    result = install(args.root, destination, apply=args.apply)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
