"""Reject linked installation paths before writing to any temporary destination."""

import pytest

from scripts import install_skills


@pytest.mark.parametrize("apply", [False, True])
@pytest.mark.parametrize("kind", ["leaf", "ancestor", "deep_ancestor", "dangling_ancestor"])
def test_install_rejects_linked_ancestors_before_any_write(tmp_path, monkeypatch, apply, kind):
    source = tmp_path / "source"
    source.mkdir()
    real = tmp_path / "real-workspace"
    if kind != "dangling_ancestor":
        real.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    destination = alias if kind == "leaf" else alias / (
        "nested/missing/workspace" if kind == "deep_ancestor" else "workspace")
    monkeypatch.setattr(install_skills, "lint", lambda *args: [])
    monkeypatch.setattr(install_skills, "check", lambda *args: [])

    def forbidden(*args, **kwargs):
        raise AssertionError("linked destination must fail before planning or copying packages")

    monkeypatch.setattr(install_skills, "package_names", forbidden)
    monkeypatch.setattr(install_skills.shutil, "copytree", forbidden)
    with pytest.raises(ValueError, match="符号链接"):
        install_skills.install(source, destination, apply=apply)
    assert not real.exists() if kind == "dangling_ancestor" else list(real.iterdir()) == []


def test_default_preview_keeps_missing_plain_destination_unmodified(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    destination = tmp_path / "new/workspace"
    monkeypatch.setattr(install_skills, "lint", lambda *args: [])
    monkeypatch.setattr(install_skills, "check", lambda *args: [])
    monkeypatch.setattr(install_skills, "package_names", lambda *args: ["synthetic-package"])
    result = install_skills.install(source, destination)
    assert result["mode"] == "dry-run" and result["backups"] == []
    assert not (tmp_path / "new").exists()
