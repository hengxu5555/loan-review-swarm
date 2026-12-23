"""Enumerate source bytes without reading runtime data, local credentials, or symlinks."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator
from pathlib import Path


def excluded_reason(path: Path) -> str | None:
    if path.name == ".env" or (path.name.startswith(".env.") and path.name != ".env.example"):
        return "local_environment"
    if path.name in {"forbidden_terms.txt", "private-terms.txt"} or ".local" in path.parts:
        return "private_configuration"
    # Inspect public neutral manifests as text and list synthetic PDFs as binary.
    # All other data, including evaluation labels and uploads, stays out of scope.
    if re.fullmatch(
        r"data/v2/(?:dev/dev-(?:00[1-9]|01[0-9]|020)|evolution/evolution-00[1-6])/"
        r"(?:manifest[.]json|docs/[0-9]{2}[.]pdf)",
        path.as_posix(),
    ):
        return None
    if path.parts[0] == "data" or path.as_posix() == "datagen/scenarios/test.yaml":
        return "dataset_not_source"
    if path.parts[:2] in {("evals", "reports"), ("evals", "cache"),
                          ("web", "test-results"), ("web", "playwright-report")}:
        return "runtime_output"
    if any(part in {".git", ".venv", "node_modules", "__pycache__", "var", "logs", "scratch", "tmp"}
           for part in path.parts):
        return "runtime_or_dependency"
    return None


def source_bytes(
    root: Path, files: list[str] | None = None, *, tracked: bool = False,
) -> Iterator[tuple[str, bytes | None, str | None]]:
    """Default to index changes. --tracked checks tracked worktree files for CI."""
    root = root.resolve()
    if tracked and files is not None:
        raise ValueError("--tracked 与显式文件不能同时使用")
    staged = files is None and not tracked
    if files is None:
        command = ["git", "ls-files", "-z"] if tracked else [
            "git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z",
        ]
        result = subprocess.run(command, cwd=root, capture_output=True, check=False)
        if result.returncode:
            raise ValueError("当前目录没有可读取的 Git 文件列表；请显式指定待检查文件")
        files = result.stdout.decode("utf-8").rstrip("\0").split("\0") if result.stdout else []
    for name in dict.fromkeys(files):
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError("检查路径必须位于仓库内")
        reason = excluded_reason(relative)
        if reason:
            yield name, None, reason
            continue
        path = root / relative
        if any((root / ancestor).is_symlink() for ancestor in (relative, *relative.parents)):
            raise ValueError("不读取符号链接文件或目录")
        if staged:
            mode = subprocess.run(["git", "ls-files", "--stage", "--", name], cwd=root,
                                  capture_output=True, check=True).stdout
            if mode.startswith(b"120000 ") or mode.startswith(b"160000 "):
                raise ValueError("不读取暂存的符号链接或子模块")
            content = subprocess.run(["git", "show", f":{name}"], cwd=root,
                                     capture_output=True, check=True).stdout
        else:
            content = path.read_bytes()
        yield name, content, None


def summarize(items: list[dict], *, files: list[str] | None, tracked: bool) -> dict:
    scanned = sum(item["status"] in {"clean", "blocked"} for item in items)
    excluded = sum(item["status"] == "excluded" for item in items)
    status = "text_scan_clean" if scanned and not excluded else "not_verified"
    if any(item["status"] == "blocked" for item in items):
        status = "blocked"
    return {
        "status": status,
        "scope": "UTF-8 source text only; excluded paths and binary files are explicitly listed",
        "items": items,
        "staged": files is None and not tracked,
        "selection": "tracked_worktree" if tracked else "explicit_files" if files is not None else "staged_index",
        "count": len(items),
        "scanned_count": scanned,
        "excluded_count": excluded,
        "binary_count": sum(item["status"] == "binary_not_scanned" for item in items),
    }
