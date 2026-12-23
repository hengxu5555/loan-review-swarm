"""Dependency inventory tests use synthetic locks and installed-metadata doubles only."""

import json
from email.message import Message
from types import SimpleNamespace

import pytest

from scripts import gen_third_party as inventory


def test_inventory_describes_current_web_stack_and_keeps_locked_sqlite_dependency(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "synthetic-app"\ndependencies = ["openjiuwen[sqlite]==0.1.22"]\n'
    )
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname = "synthetic-app"\nversion = "1.0.0"\n'
        '[[package]]\nname = "openjiuwen"\nversion = "0.1.22"\n'
        '[[package]]\nname = "aiosqlite"\nversion = "0.22.1"\n'
    )
    web = tmp_path / "web"
    web.mkdir()
    (web / "package.json").write_text(json.dumps({
        "dependencies": {"react": "^18.0.0"}, "devDependencies": {"vite": "^7.0.0"},
    }))
    (web / "package-lock.json").write_text(json.dumps({"packages": {
        "node_modules/react": {"version": "18.3.1", "license": "LicenseRef-Synthetic-Web"},
        "node_modules/vite": {"version": "7.3.7"},
    }}))
    seen = []

    def metadata(name, version):
        seen.append((name, version))
        return "LicenseRef-Synthetic-Python", "installed_metadata"

    monkeypatch.setattr(inventory, "license_for", metadata)
    result = inventory.render(tmp_path)

    assert "复赛中文 Web 工作台" in result and "web/src/final/" in result
    assert "React" in result and "FastAPI" in result and "TypeScript" in result
    assert "新版主线无前端" not in result and "等只用于保留调试工作台" not in result
    assert "许可证字段" in result and "web/package-lock.json" in result
    assert "| openjiuwen | 0.1.22 | 直接运行依赖 |" in result
    assert "| aiosqlite | 0.22.1 | 传递或开发依赖 |" in result
    assert "| react | 18.3.1 | LicenseRef-Synthetic-Web |" in result
    assert "| vite | 7.3.7 | 待核发行包 |" in result
    assert seen == [("aiosqlite", "0.22.1"), ("openjiuwen", "0.1.22")]


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ([("License-Expression", "LicenseRef-Synthetic"), ("License", "ignored")], "LicenseRef-Synthetic"),
        ([("License", "Synthetic license\nFull synthetic text")], "Synthetic license"),
        ([("Classifier", "License :: OSI Approved :: Synthetic Test License")], "Synthetic Test License"),
        ([], "发行包元数据未声明，待人工核对"),
    ],
)
def test_license_comes_only_from_matching_installed_metadata(monkeypatch, headers, expected):
    metadata = Message()
    for key, value in headers:
        metadata[key] = value
    distribution = SimpleNamespace(version="1.0.0", metadata=metadata)
    monkeypatch.setattr(inventory.importlib.metadata, "distribution", lambda name: distribution)
    assert inventory.license_for("synthetic-package", "1.0.0") == (expected, "installed_metadata")


def test_inventory_does_not_borrow_license_from_different_installed_version(monkeypatch):
    class WrongVersion:
        version = "2.0.0"

        @property
        def metadata(self):
            pytest.fail("Metadata from a different version must not be read")

    monkeypatch.setattr(inventory.importlib.metadata, "distribution", lambda name: WrongVersion())
    assert inventory.license_for("synthetic-package", "1.0.0") == (
        "安装版本与锁文件不同，待核", "version_mismatch",
    )


def test_inventory_keeps_uninstalled_package_unverified(monkeypatch):
    def missing(name):
        raise inventory.importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(inventory.importlib.metadata, "distribution", missing)
    assert inventory.license_for("synthetic-package", "1.0.0") == (
        "未安装该锁定版本，待核发行包", "unavailable",
    )
