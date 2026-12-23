"""Structural material verification, separate from model/rule accuracy evaluation."""

import json
import re
from hashlib import sha256
from pathlib import Path

import pdfplumber

from loanreview.schemas import CaseFacts
from loanreview.schemas.evaluation import GroundTruthV2

from .defects import DEFECTS
from .generate import CHECKS
from .render_v2 import WATERMARK
from .traps import TRAPS


def hashes(root: Path) -> dict[str, str]:
    root = root.resolve()
    if "test" in root.parts:
        raise ValueError("封存集不在生成验证范围")
    return {
        str(path.relative_to(root)): sha256(path.read_bytes()).hexdigest()
        for split in ("dev", "evolution")
        for path in sorted((root / split).rglob("*"))
        if path.is_file() and not path.is_symlink() and "test" not in path.relative_to(root).parts
    }


def verify(root: Path) -> dict:
    root = root.resolve()
    if "test" in root.parts:
        raise ValueError("封存集不在生成验证范围")
    totals = {"cases": 0, "files": 0, "pages": 0, "scanned_pages": 0, "digital_log_entries_checked": 0}
    layouts: dict[str, set[str]] = {}
    defects, traps = set(), set()
    for split in ("dev", "evolution"):
        for case in sorted((root / split).glob("*")):
            if not case.is_dir():
                continue
            truth = GroundTruthV2.model_validate_json((case / "ground_truth.json").read_text())
            facts = CaseFacts.model_validate_json((case / "facts_truth.json").read_text())
            assert facts.case_id == truth.case_id == case.name
            assert {f.check_id for f in truth.expected_findings} == set(CHECKS)
            manifest = json.loads((case / "manifest.json").read_text())
            logs = json.loads((case / "render_log.json").read_text())
            totals["cases"] += 1
            if split == "dev":
                defects.update(truth.injected_defects)
                traps.update(truth.traps)
            for file in manifest["files"]:
                path = case / "docs" / file["file"]
                assert re.fullmatch(r"\d{2}\.pdf", file["file"])
                assert file["sha256"] == sha256(path.read_bytes()).hexdigest()
                layouts.setdefault(file["doc_type"], set()).add(file["layout"])
                totals["files"] += 1
                with pdfplumber.open(path) as pdf:
                    assert len(pdf.pages) == file["pages"]
                    for number, page in enumerate(pdf.pages, 1):
                        totals["pages"] += 1
                        text = page.extract_text() or ""
                        if number in file["scanned_pages"]:
                            assert not text.strip(), f"hidden text in scan: {path}:{number}"
                            assert page.images, f"missing raster image: {path}:{number}"
                            totals["scanned_pages"] += 1
                        else:
                            assert WATERMARK in text
                            normalized = re.sub(r"\s", "", text)
                            for entries in logs[file["file"]].values():
                                for entry in entries:
                                    if entry["page"] == number:
                                        assert re.sub(r"\s", "", entry["line_text"]) in normalized, (path, entry)
                                        totals["digital_log_entries_checked"] += 1
    return {
        **totals,
        "scan_fraction": totals["scanned_pages"] / totals["pages"] if totals["pages"] else 0,
        "layouts": {key: sorted(value) for key, value in sorted(layouts.items())},
        "covered_checks": sorted({check for defect in defects for check in DEFECTS[defect]["triggers"]}),
        "covered_defects": sorted(defects),
        "covered_traps": sorted(traps),
        "all_six_traps": set(TRAPS) <= traps,
        "model_calls": 0,
        "human_annotations": 0,
    }


def main() -> int:
    import argparse
    import platform
    from tempfile import TemporaryDirectory

    from .build import build

    parser = argparse.ArgumentParser(description="验证开发材料；可在本环境独立重建并比较全部摘要")
    parser.add_argument("--root", type=Path, default=Path("data/v2"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--hashes-out", type=Path, required=True)
    parser.add_argument("--rebuild-compare", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if "test" in root.parts:
        parser.error("封存集不在生成验证范围")
    report = verify(root)
    first = hashes(root)
    if args.rebuild_compare:
        with TemporaryDirectory(prefix="loanreview-repro-") as temporary:
            second = Path(temporary) / "corpus"
            build(second)
            if first != hashes(second):
                raise ValueError("同环境独立重建的材料摘要不一致，不能签发复现证据")
        report["reproducibility"] = {"identical": True, "files": len(first), "environment": platform.platform()}
    else:
        report["reproducibility"] = {"identical": None, "reason": "未要求独立重建"}
    for path, value in ((args.out, report), (args.hashes_out, first)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"cases": report["cases"], "files": report["files"],
                      "reproducibility": report["reproducibility"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
