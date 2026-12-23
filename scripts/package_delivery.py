"""Create a deterministic local source package from an explicit allowlist, never publish it."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = (
    "src", "datagen", "scripts", "docs", "specs", "skills", "agents", "flows",
    "deploy", "evals", "tests", "legacy", "spikes", ".github", "web/src", "web/public", "web/e2e",
    "web/e2e-backend", "ecosystem",
)
ROOT_FILES = (
    "AGENTS.md", "README.md", "LICENSE", "NOTICE", "THIRD_PARTY.md", "pyproject.toml", "uv.lock",
    "Makefile", ".gitignore", ".env.example", ".pre-commit-config.yaml", "data/README.md",
    "web/package.json", "web/package-lock.json", "web/tsconfig.json", "web/tsconfig.node.json",
    "web/vite.config.ts", "web/index.html", "web/openapi.json", "web/playwright.config.ts",
    "web/playwright.backend.config.ts",
    "Dockerfile", ".dockerignore", "docker-compose.yml", "docker-compose.yaml", "deploy/.env.example",
    ".secrets.baseline", "deploy/Caddyfile.example",
)
EXTENSIONS = {".py", ".md", ".toml", ".yaml", ".yml", ".json", ".txt", ".sh", ".html", ".css", ".ts", ".tsx", ".svg"}
EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache",
    "var", "logs", "runs", "reports", "cache", "dist", "coverage", "test", "test-results", "playwright-report",
}
EXTRA_FILES = {"docs/presentation/loan-review-local-delivery.pptx"}
EXCLUDED_FILES = {"datagen/scenarios/test.yaml"}
REQUIRED = {"README.md", "LICENSE", "NOTICE", "THIRD_PARTY.md", "pyproject.toml", "uv.lock", "Makefile"}


def allowed(path: Path) -> bool:
    name = path.as_posix()
    if name in EXCLUDED_FILES or any(part in EXCLUDED_DIRS for part in path.parts):
        return False
    if path.name.startswith(".env") or path.name.lower().endswith((".pem", ".key", ".db", ".sqlite", ".log")):
        return False
    community_patch = path.parts[:2] == ("docs", "community") and path.suffix == ".patch"
    return name in EXTRA_FILES or path.name in {"LICENSE", "NOTICE"} or path.suffix in EXTENSIONS or community_patch


def source_files(root: Path) -> list[Path]:
    files: set[Path] = set()
    for name in ROOT_FILES:
        path = root / name
        if path.is_symlink():
            raise ValueError(f"白名单文件不可为符号链接：{name}")
        if path.is_file():
            files.add(Path(name))
    for folder in FOLDERS:
        base = root / folder
        if base.is_symlink():
            raise ValueError(f"白名单目录不可为符号链接：{folder}")
        if not base.is_dir():
            continue
        for current, dirs, names in os.walk(base, followlinks=False):
            dirs[:] = sorted(name for name in dirs if name not in EXCLUDED_DIRS and not name.startswith("."))
            for name in dirs:
                if (Path(current) / name).is_symlink():
                    raise ValueError("源码目录包含符号链接，停止打包")
            for name in sorted(names):
                path = Path(current) / name
                relative = path.relative_to(root)
                if not allowed(relative):
                    continue
                if path.is_symlink() or not path.is_file():
                    raise ValueError(f"源码文件不可为链接或特殊文件：{relative}")
                files.add(relative)
    if REQUIRED - {path.as_posix() for path in files}:
        raise ValueError("缺少必需交付文件")
    return sorted(files, key=lambda path: path.as_posix())


def package(root: Path, output: Path) -> dict:
    root, output = root.resolve(), output.expanduser().resolve()
    if output.exists():
        raise ValueError("交付输出目录必须不存在，不覆盖已有文件")
    for folder in FOLDERS:
        if output.is_relative_to(root / folder):
            raise ValueError("输出目录不可位于打包源码树内")
    # Snapshot once so file digests and ZIP contents cannot diverge if another task edits a source.
    contents = {path.as_posix(): (root / path).read_bytes() for path in source_files(root)}
    manifest = {
        "format": "loanreview-local-source-v1",
        "scope": "allowlisted_source_and_delivery_documents",
        "synthetic_data": "not_bundled; regenerate dev/evolution locally",
        "files": [{"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                  for name, data in contents.items()],
        "excluded": ["real environment files", "state databases and run reports", "dependencies", "sealed data"],
        "not_verified": [
            "private forbidden-term list", "human review labels", "native WorkSwarm", "rights declarations",
        ],
    }
    encoded = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    output.mkdir(parents=True, mode=0o700)
    target = output / "loan-review-swarm-source.zip"
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_STORED) as archive:
        for name, data in [*contents.items(), ("DELIVERY_MANIFEST.json", encoded)]:
            info = zipfile.ZipInfo(f"loan-review-swarm/{name}", date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            archive.writestr(info, data)
    (output / "manifest.json").write_bytes(encoded)
    result = {
        "format": manifest["format"], "files": len(contents), "archive": target.name,
        "archive_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "manifest_sha256": hashlib.sha256(encoded).hexdigest(),
        "published": False, "sensitive_review": "not_certified",
    }
    (output / "package.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = package(ROOT, args.out)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
