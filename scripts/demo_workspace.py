"""Create/reset only repository-owned demo directories with an explicit manifest ID."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKER = ".loanreview-demo.json"
CHILDREN = {MARKER, "materials", "runs", "logs", "lr", "acceptance"}


def location(root: Path, name: str) -> Path:
    if not re.fullmatch(r"[a-z][a-z0-9-]{2,31}", name):
        raise ValueError("演示名称限3至32个小写字母、数字和连字符")
    root = root.resolve()
    base = root / "var/demos"
    if any(part.is_symlink() for part in (root / "var", base, base / name)):
        raise ValueError("演示路径不能是符号链接")
    return base / name


def create(root: Path, name: str) -> dict:
    target = location(root, name)
    if target.exists():
        raise ValueError("演示目录已存在；不覆盖现有文件")
    target.mkdir(parents=True, mode=0o700)
    manifest = {
        "format": "loanreview-isolated-demo-v1",
        "id": uuid.uuid4().hex,
        "repository": str(root.resolve()),
        "directory": str(target),
        "synthetic_only": True,
    }
    (target / MARKER).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest


def reset(root: Path, name: str, expected_id: str, *, apply: bool = False) -> dict:
    target = location(root, name)
    marker = target / MARKER
    if not marker.is_file() or marker.is_symlink():
        raise ValueError("缺少可信演示manifest；拒绝清理")
    manifest = json.loads(marker.read_text())
    if (
        manifest.get("format") != "loanreview-isolated-demo-v1"
        or manifest.get("id") != expected_id
        or not expected_id
        or manifest.get("repository") != str(root.resolve())
        or manifest.get("directory") != str(target)
        or manifest.get("synthetic_only") is not True
    ):
        raise ValueError("演示manifest与预览身份不一致；拒绝清理")
    if any(path.is_symlink() for path in target.rglob("*")):
        raise ValueError("演示目录含符号链接；拒绝清理")
    if any(path.name not in CHILDREN for path in target.iterdir()):
        raise ValueError("演示目录含未登记内容；拒绝清理")
    plan = {
        "mode": "apply" if apply else "dry-run",
        "directory": str(target),
        "id": expected_id,
        "remove": sorted(str(path.relative_to(target)) for path in target.iterdir() if path.name != MARKER),
    }
    if apply:
        # Delete only known child directories; retain the ownership manifest.
        for relative in plan["remove"]:
            child = target / relative
            if not child.is_dir():
                raise ValueError("已登记演示子项不是目录；拒绝清理")
        for relative in plan["remove"]:
            shutil.rmtree(target / relative)
    return plan


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["create", "reset"])
    parser.add_argument("--name", required=True)
    parser.add_argument("--expected-id", default="")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        result = (
            create(ROOT, args.name)
            if args.action == "create"
            else reset(ROOT, args.name, args.expected_id, apply=args.apply)
        )
    except (ValueError, OSError):
        print("拒绝执行：仅支持本仓库 var/demos 下有匹配 manifest 的隔离演示目录。")
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
