import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from scripts.package_delivery import REQUIRED, package


def source_root(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    for name in REQUIRED:
        (root / name).write_text("synthetic source fixture\n")
    for name in ("src/demo.py", "tests/test_demo.py", "docs/report.md", "evals/cases/dev.yaml", ".env.example"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic allowed fixture\n")
    return root


def test_package_is_repeatable_and_excludes_runtime_or_sealed_content(tmp_path: Path, monkeypatch):
    root = source_root(tmp_path)
    excluded = (
        ".env", "src/.env.local", "var/state.db", "data/test/answers.json", "datagen/scenarios/test.yaml",
        "evals/reports/private.json", "evals/cache/secret.json", "web/node_modules/pkg/source.js",
        "tests/__pycache__/test.cpython.pyc",
    )
    for name in excluded:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("must never be read")
    original = Path.read_bytes

    def read_only_allowed(path):
        assert not path.is_relative_to(root) or path.relative_to(root).as_posix() not in excluded
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read_only_allowed)
    first = package(root, tmp_path / "first")
    second = package(root, tmp_path / "second")
    assert first == second and first["sensitive_review"] == "not_certified"
    assert first["archive_sha256"] == hashlib.sha256((tmp_path / "first" / first["archive"]).read_bytes()).hexdigest()
    with zipfile.ZipFile(tmp_path / "first" / first["archive"]) as archive:
        names = archive.namelist()
        assert "loan-review-swarm/.env.example" in names
        assert all(f"loan-review-swarm/{name}" not in names for name in excluded)
        manifest = json.loads(archive.read("loan-review-swarm/DELIVERY_MANIFEST.json"))
        for row in manifest["files"]:
            assert row["sha256"] == hashlib.sha256(archive.read("loan-review-swarm/" + row["path"])).hexdigest()


def test_package_refuses_symlinks_existing_output_and_source_output(tmp_path: Path):
    root = source_root(tmp_path)
    package(root, tmp_path / "out")
    with pytest.raises(ValueError, match="必须不存在"):
        package(root, tmp_path / "out")
    with pytest.raises(ValueError, match="源码树"):
        package(root, root / "src/output")
    (root / "src/link.py").symlink_to(root / "README.md")
    with pytest.raises(ValueError, match="链接"):
        package(root, tmp_path / "new-output")
    assert not (tmp_path / "new-output").exists()


def test_semifinal_assets_deployment_and_e2e_sources_are_bundled_but_artifacts_are_not(tmp_path):
    root = source_root(tmp_path)
    included = ("Dockerfile", ".dockerignore", "docker-compose.yml", "deploy/.env.example", ".secrets.baseline",
                "deploy/Caddyfile.example", "docs/community/skill-readonly.patch",
                "web/e2e/workbench.spec.ts", "web/playwright.config.ts", "ecosystem/assets/example/SKILL.md",
                "web/e2e-backend/scenarios.spec.ts", "web/playwright.backend.config.ts",
                "ecosystem/assets/example/LICENSE", "ecosystem/probes/run.py")
    excluded = ("deploy/.env", "deploy/.env.local", "web/test-results/test.json", "web/playwright-report/index.html",
                "ecosystem/assets/example/__pycache__/script.pyc", "ecosystem/.env", "src/unreviewed.patch")
    for name in (*included, *excluded):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic fixture")
    result = package(root, tmp_path / "bundle")
    with zipfile.ZipFile(tmp_path / "bundle" / result["archive"]) as archive:
        names = set(archive.namelist())
    assert all("loan-review-swarm/" + path in names for path in included)
    assert not any("loan-review-swarm/" + path in names for path in excluded)
