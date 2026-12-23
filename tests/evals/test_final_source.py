"""Source verification uses a minimal temporary repository, never a real corpus."""

import hashlib
import json
import zipfile

import pytest

from evals.final import FinalGuardError
from evals.final_source import verify_frozen_source
from scripts.package_delivery import REQUIRED, package


@pytest.fixture
def frozen(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    for name in REQUIRED:
        (root / name).write_text("synthetic source fixture\n")
    (root / "src").mkdir()
    (root / "src/application.py").write_text("VALUE = 1\n")
    result = package(root, tmp_path / "delivery")
    archive = tmp_path / "delivery" / result["archive"]
    return root, archive, "source-sha256:" + result["archive_sha256"]


def test_frozen_source_matches_manifest_and_live_bytes(frozen):
    root, archive, revision = frozen
    result = verify_frozen_source(revision, archive, root=root)
    assert result == {"revision": revision, "package_sha256": revision[14:], "source_files": len(REQUIRED) + 1}


@pytest.mark.parametrize("mutation", ["edit", "add", "delete", "symlink", "revision"])
def test_live_source_changes_are_refused(frozen, mutation):
    root, archive, revision = frozen
    path = root / "src/application.py"
    if mutation == "edit":
        path.write_text("VALUE = 2\n")
    elif mutation == "add":
        (root / "src/new.py").write_text("extra\n")
    elif mutation == "delete":
        path.unlink()
    elif mutation == "symlink":
        path.unlink()
        path.symlink_to(root / "README.md")
    else:
        revision = "source-sha256:" + "0" * 64
    with pytest.raises(FinalGuardError):
        verify_frozen_source(revision, archive, root=root)


@pytest.mark.parametrize("mutation", ["extra", "duplicate", "traversal", "tamper"])
def test_package_inventory_is_verified_even_with_matching_outer_hash(frozen, mutation):
    root, archive, _ = frozen
    with zipfile.ZipFile(archive) as source:
        items = {item.filename: source.read(item) for item in source.infolist()}
    metadata = "loan-review-swarm/DELIVERY_MANIFEST.json"
    if mutation == "traversal":
        document = json.loads(items[metadata])
        document["files"][0]["path"] = "../outside.py"
        items[metadata] = json.dumps(document).encode()
    elif mutation == "tamper":
        items["loan-review-swarm/src/application.py"] = b"tampered"
    else:
        items["loan-review-swarm/unlisted.py"] = b"extra"
    with zipfile.ZipFile(archive, "w") as target:
        for name, content in items.items():
            target.writestr(name, content)
        if mutation == "duplicate":
            with pytest.warns(UserWarning, match="Duplicate name"):
                target.writestr(metadata, items[metadata])
    revision = "source-sha256:" + hashlib.sha256(archive.read_bytes()).hexdigest()
    with pytest.raises(FinalGuardError) as caught:
        verify_frozen_source(revision, archive, root=root)
    assert caught.value.code == "source_package_mismatch"


def test_runtime_output_is_not_part_of_frozen_source(frozen):
    root, archive, revision = frozen
    (root / "var").mkdir()
    (root / "var/runtime.json").write_text("{}")
    verify_frozen_source(revision, archive, root=root)


def test_missing_and_symlink_packages_are_refused(frozen, tmp_path):
    root, archive, revision = frozen
    linked = tmp_path / "linked.zip"
    linked.symlink_to(archive)
    for path in [linked, tmp_path / "missing.zip"]:
        with pytest.raises(FinalGuardError) as caught:
            verify_frozen_source(revision, path, root=root)
        assert caught.value.code == "invalid_source_package"


def test_archive_replacement_cannot_pair_old_digest_with_new_source(frozen, tmp_path, monkeypatch):
    root, archive, revision = frozen
    original_source = (root / "README.md").read_bytes()
    (root / "README.md").write_text("different frozen content")
    replacement = package(root, tmp_path / "replacement")
    new_bytes = (tmp_path / "replacement" / replacement["archive"]).read_bytes()
    (root / "README.md").write_bytes(original_source)
    original_zip = zipfile.ZipFile

    def swap_at_archive_open(*args, **kwargs):
        archive.write_bytes(new_bytes)
        (root / "README.md").write_text("different frozen content")
        return original_zip(*args, **kwargs)

    monkeypatch.setattr(zipfile, "ZipFile", swap_at_archive_open)
    with pytest.raises(FinalGuardError) as caught:
        verify_frozen_source(revision, archive, root=root)
    assert caught.value.code == "source_package_mismatch"
