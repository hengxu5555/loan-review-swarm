"""Installer and experience import tests use temporary workspaces only."""

import json
import shutil
from pathlib import Path

import pytest

from scripts.install_skills import install
from scripts.pull_evolutions import pull

ROOT = Path(__file__).resolve().parents[2]


def test_install_preview_then_backup_existing_workspace(tmp_path: Path) -> None:
    """SKL-R3.1 RT-R1.3: seven-package copying and backups, without a WorkSwarm launch claim."""
    workspace = tmp_path / "workspace"
    assert len(install(ROOT, workspace)["packages"]) == 7
    assert not workspace.exists()
    first = install(ROOT, workspace, apply=True)
    assert len(list((workspace / "skills").iterdir())) == 7
    assert "lr-conditions" not in first["packages"]
    target = workspace / "skills/lr-chief/local-note.txt"
    target.write_text("preserve this existing file in backup")
    second = install(ROOT, workspace, apply=True)
    assert len(second["backups"]) == 8
    backup = next(Path(path) for path in second["backups"] if "lr-chief.bak" in path)
    assert (backup / "local-note.txt").read_text() == "preserve this existing file in backup"


def test_install_rejects_missing_skill_and_symlink(tmp_path: Path) -> None:
    """SKL-R3.1 RT-R1.3: validation happens before copying any package."""
    repo = tmp_path / "repo"
    for directory in ("agents", "skills"):
        shutil.copytree(ROOT / directory, repo / directory)
    shutil.rmtree(repo / "skills/lr-payment")
    with pytest.raises(ValueError, match="校验失败"):
        install(repo, tmp_path / "workspace", apply=True)
    assert not (tmp_path / "workspace").exists()
    (tmp_path / "link").symlink_to(tmp_path / "other", target_is_directory=True)
    with pytest.raises(ValueError, match="符号链接"):
        install(ROOT, tmp_path / "link", apply=True)


def test_evolution_import_requires_review_and_matching_preview(tmp_path: Path) -> None:
    """SKL-R4.2: import preserves SDK records and requires separately bound operator review."""
    repo = tmp_path / "repo"
    for directory in ("agents", "skills"):
        shutil.copytree(ROOT / directory, repo / directory)
    source = tmp_path / "runtime-skills"
    directory = source / "lr-payment"
    directory.mkdir(parents=True)
    record = {
        "skill_id": "lr-payment",
        "version": "1.0.0",
        "entries": [
            {
                "id": "synthetic-test-entry",
                "source": "synthetic_test",
                "timestamp": "2026-01-01T00:00:00Z",
                "context": "仅临时目录中的人工测试夹具",
                "applied": False,
                "score": 0.5,
                "change": {
                    "action": "append",
                    "section": "Examples",
                    "target": "body",
                    "content": "说明需引用本案原文。",
                },
            }
        ],
    }
    (directory / "evolutions.json").write_text(json.dumps(record))
    preview = pull(source, repo)
    assert preview["count"] == 1
    assert not (repo / "skills/lr-payment/evolutions.json").exists()
    with pytest.raises(ValueError, match="reviewer"):
        pull(source, repo, apply=True)
    with pytest.raises(ValueError, match="expected_digest"):
        pull(source, repo, apply=True, reviewer="测试人审", expected_digest="old")
    applied = pull(source, repo, apply=True, reviewer="测试人审", expected_digest=preview["digest"])
    assert applied["count"] == 1
    assert json.loads((repo / "skills/lr-payment/evolutions.json").read_text()) == record
    assert pull(source, repo)["count"] == 0
    record["entries"][0]["change"]["target"] = "script"
    (directory / "evolutions.json").write_text(json.dumps(record))
    with pytest.raises(ValueError, match="不接受脚本"):
        pull(source, repo)
