"""Verify frozen source bytes before the one-shot final reservation is consumed."""

from __future__ import annotations

import hashlib
import io
import json
import stat
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

from scripts.package_delivery import FOLDERS, ROOT_FILES, source_files

from .artifacts import ROOT
from .final import FinalGuardError

MAX_PACKAGE_BYTES = 100 * 1024 * 1024


def validate_source_location(package: Path, root: Path, sealed: Path) -> None:
    """Inspect path relationships only, before opening source bytes or reserving the corpus."""
    package, root, sealed = package.resolve(), root.resolve(), sealed.resolve()
    if (package.is_relative_to(sealed) or root.is_relative_to(sealed)
            or any(sealed.is_relative_to(root / folder) for folder in FOLDERS)
            or any((root / name).is_relative_to(sealed) for name in ROOT_FILES)):
        raise FinalGuardError("source_overlaps_sealed", "冻结源码包和源码白名单必须与封存材料隔离")


def verify_frozen_source(revision: str, package: Path, *, root: Path = ROOT) -> dict[str, str | int]:
    """No ZIP extraction, imports from the package, or corpus access."""
    root = root.resolve()
    package = package.expanduser().absolute()
    if package.is_symlink() or not package.is_file() or package.stat().st_size > MAX_PACKAGE_BYTES:
        raise FinalGuardError("invalid_source_package", "冻结源码包必须为大小受限的真实文件")
    with package.open("rb") as stream:
        snapshot = stream.read(MAX_PACKAGE_BYTES + 1)
    if len(snapshot) > MAX_PACKAGE_BYTES:
        raise FinalGuardError("invalid_source_package", "冻结源码包超过大小限制")
    sha = hashlib.sha256(snapshot).hexdigest()
    if revision.startswith("source-sha256:"):
        if revision.removeprefix("source-sha256:") != sha:
            raise FinalGuardError("source_revision_mismatch", "冻结版本与源码包摘要不一致")
    elif revision.startswith("git:"):
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=False)
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                               cwd=root, capture_output=True, text=True, check=False)
        if head.returncode or dirty.returncode or head.stdout.strip() != revision[4:] or dirty.stdout.strip():
            raise FinalGuardError("source_revision_mismatch", "当前仓库不是声明的干净冻结提交")
    else:
        raise FinalGuardError("invalid_revision", "冻结版本须为源码包摘要或真实git提交")
    try:
        with zipfile.ZipFile(io.BytesIO(snapshot)) as archive:
            items = archive.infolist()
            names = [item.filename for item in items]
            if (len(items) > 10000 or len(names) != len(set(names))
                    or sum(item.file_size for item in items) > MAX_PACKAGE_BYTES
                    or any(item.is_dir() or stat.S_ISLNK(item.external_attr >> 16) for item in items)):
                raise ValueError("source package inventory invalid")
            metadata = "loan-review-swarm/DELIVERY_MANIFEST.json"
            if archive.getinfo(metadata).file_size > 5 * 1024 * 1024:
                raise ValueError("manifest too large")
            manifest = json.loads(archive.read(metadata))
            if manifest.get("format") != "loanreview-local-source-v1":
                raise ValueError("manifest format invalid")
            rows = manifest["files"]
            if not isinstance(rows, list) or not rows:
                raise ValueError("empty inventory")
            current = {path.as_posix() for path in source_files(root)}
            declared = set()
            for row in rows:
                relative = PurePosixPath(row["path"])
                if (relative.is_absolute() or ".." in relative.parts or "\\" in row["path"]
                        or relative.as_posix() != row["path"] or row["path"] in declared):
                    raise ValueError("invalid source path")
                declared.add(row["path"])
                if row["path"] not in current:
                    raise ValueError("source inventory changed")
                data = archive.read("loan-review-swarm/" + row["path"])
                live = root / row["path"]
                if (live.is_symlink() or not live.resolve().is_relative_to(root)
                        or len(data) != row["bytes"] or hashlib.sha256(data).hexdigest() != row["sha256"]
                        or hashlib.sha256(live.read_bytes()).hexdigest() != row["sha256"]):
                    raise ValueError("source bytes changed")
            if declared != current or set(names) != {metadata, *("loan-review-swarm/" + path for path in declared)}:
                raise ValueError("source inventory mismatch")
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
        raise FinalGuardError("source_package_mismatch", "冻结源码清单、摘要或当前工作区内容不一致") from exc
    return {"revision": revision, "package_sha256": sha, "source_files": len(current)}
