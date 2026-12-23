"""Public synthetic files are scanned, annotations and runtime uploads stay isolated."""

from pathlib import Path

from scripts.source_scan import excluded_reason


def test_canonical_demo_paths_are_in_scope():
    for sample in ("dev/dev-001", "dev/dev-020", "evolution/evolution-006"):
        root = Path("data/v2") / sample
        assert excluded_reason(root / "manifest.json") is None
        assert excluded_reason(root / "docs/01.pdf") is None


def test_other_data_is_not_public():
    for relative in (
        "dev/dev-001/ground_truth.json",
        "dev/dev-001/docs/attachment.pdf",
        "dev/dev-099/manifest.json",
        "evolution/evolution-007/manifest.json",
        "test/test-001/manifest.json",
        "uploaded/file.pdf",
    ):
        assert excluded_reason(Path("data/v2") / relative) == "dataset_not_source"
