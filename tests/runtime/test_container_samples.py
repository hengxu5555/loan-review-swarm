"""Only generated dev/evolution documents and bounded public metadata enter runtime."""

import hashlib
import json
from pathlib import Path

import pytest

from scripts.container_samples import export_samples


def corpus(root: Path):
    for split, count in (("dev", 20), ("evolution", 6)):
        for index in range(1, count + 1):
            cid = f"{split}-{index:03d}"
            case = root / split / cid
            (case / "docs").mkdir(parents=True)
            material = b"%PDF-synthetic-export-fixture"
            (case / "docs/01.pdf").write_bytes(material)
            (case / "ground_truth.json").write_text('"never export answers"')
            (case / "manifest.json").write_text(json.dumps({
                "case_id": cid, "synthetic": True, "schema": "synthetic-manifest-v2",
                "review_date": "2026-09-10", "private_extra": "do not copy arbitrary metadata",
                "files": [{"file": "01.pdf", "sha256": hashlib.sha256(material).hexdigest(),
                           "pages": 1, "doc_type": "do not export classification hints"}],
            }))


def test_export_has_only_public_materials_and_does_not_discover_sealed(tmp_path):
    source = tmp_path / "generated"
    corpus(source)
    # Never traverse or read a test tree, even if one is present beside dev/evolution.
    (source / "test").symlink_to(tmp_path / "not-readable")
    output = tmp_path / "public"
    export_samples(source, output)
    files = list(output.rglob("*"))
    assert len(list(output.rglob("*.pdf"))) == 26
    assert len(list(output.rglob("manifest.json"))) == 26
    assert not any(p.name in {"test", "ground_truth.json"} for p in files)
    meta = json.loads((output / "dev/dev-001/manifest.json").read_text())
    assert set(meta) == {"schema", "case_id", "synthetic", "review_date", "files"}
    assert set(meta["files"][0]) == {"file", "sha256", "pages"}
    with pytest.raises(ValueError, match="存在"):
        export_samples(source, output)


@pytest.mark.parametrize("unsafe", ["../outside.pdf", "symlink", "wrong-hash"])
def test_export_rejects_unsafe_manifest_and_material_bytes(tmp_path, unsafe):
    source = tmp_path / "generated"
    corpus(source)
    case = source / "dev/dev-001"
    path = case / "manifest.json"
    meta = json.loads(path.read_text())
    if unsafe == "symlink":
        (case / "docs/01.pdf").unlink()
        (case / "docs/01.pdf").symlink_to(tmp_path / "foreign.pdf")
    elif unsafe == "wrong-hash":
        (case / "docs/01.pdf").write_bytes(b"changed")
    else:
        meta["files"][0]["file"] = unsafe
        path.write_text(json.dumps(meta))
    with pytest.raises(ValueError):
        export_samples(source, tmp_path / "public")
