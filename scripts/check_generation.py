"""Verify v2 manifests and PDFs against generation evidence without opening answer files."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import pypdfium2 as pdfium

ROOT = Path(__file__).resolve().parents[1]


def verify(root: Path, evidence_path: Path, hashes_path: Path) -> dict:
    root = root.resolve()
    if "test" in root.parts:
        raise ValueError("封存集不在本地验收范围")
    evidence = json.loads(evidence_path.read_text())
    expected_hashes = json.loads(hashes_path.read_text())
    totals = {"cases": 0, "files": 0, "pages": 0, "scanned_pages": 0}
    checked: set[str] = set()
    layouts: dict[str, set[str]] = {}

    def check_hash(path: Path) -> None:
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
            raise ValueError("生成材料路径无效或越界")
        name = path.relative_to(root).as_posix()
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if expected_hashes.get(name) != actual:
            raise ValueError(f"生成材料摘要不一致：{name}")
        checked.add(name)

    for split in ("dev", "evolution"):
        split_dir = root / split
        if split_dir.is_symlink() or not split_dir.is_dir():
            raise ValueError(f"缺少本地合成目录：{split}")
        for case in sorted(split_dir.iterdir()):
            if case.is_symlink() or not case.is_dir():
                raise ValueError(f"合成案件目录无效：{case.name}")
            manifest_path = case / "manifest.json"
            check_hash(manifest_path)
            manifest = json.loads(manifest_path.read_text())
            if (
                manifest.get("schema") != "synthetic-manifest-v2"
                or manifest.get("synthetic") is not True
                or manifest.get("case_id") != case.name
            ):
                raise ValueError(f"合成材料清单标识不一致：{case.name}")
            totals["cases"] += 1
            filenames = []
            if (case / "docs").is_symlink():
                raise ValueError("材料目录不能是符号链接")
            for item in manifest["files"]:
                filename = item["file"]
                if not re.fullmatch(r"\d{2}\.pdf", filename) or filename in filenames:
                    raise ValueError("材料文件名无效或重复")
                filenames.append(filename)
                path = case / "docs" / filename
                check_hash(path)
                if item["sha256"] != expected_hashes[path.relative_to(root).as_posix()]:
                    raise ValueError(f"清单与生成证据摘要不同：{case.name}/{filename}")
                with pdfium.PdfDocument(path) as pdf:
                    pages = len(pdf)
                if type(item["pages"]) is not int or item["pages"] != pages:
                    raise ValueError("材料真实页数与清单不一致")
                scans = item["scanned_pages"]
                if (
                    not isinstance(scans, list)
                    or any(type(page) is not int or not 1 <= page <= pages for page in scans)
                    or len(scans) != len(set(scans))
                ):
                    raise ValueError("扫描页索引无效")
                totals["files"] += 1
                totals["pages"] += pages
                totals["scanned_pages"] += len(scans)
                layouts.setdefault(item["doc_type"], set()).add(item["layout"])
            if {path.name for path in (case / "docs").iterdir()} != set(filenames):
                raise ValueError(f"存在未登记材料：{case.name}")
    for key, actual in totals.items():
        if evidence.get(key) != actual:
            raise ValueError(f"生成证据汇总不符：{key}")
    expected_materials = {
        name for name in expected_hashes
        if name.startswith(("dev/", "evolution/"))
        and (name.endswith("/manifest.json") or re.fullmatch(r"(?:dev|evolution)/[^/]+/docs/\d{2}\.pdf", name))
    }
    if expected_materials != checked or not totals["cases"]:
        raise ValueError("生成摘要清单不完整或没有材料")
    observed_layouts = {key: sorted(value) for key, value in sorted(layouts.items())}
    if evidence.get("layouts") != observed_layouts:
        raise ValueError("版式覆盖与生成证据不符")
    fraction = totals["scanned_pages"] / totals["pages"]
    if abs(evidence.get("scan_fraction", -1) - fraction) > 1e-12:
        raise ValueError("扫描比例与生成证据不符")
    return {
        "status": "generation_artifacts_verified",
        "verification_kind": "manifest_and_pdf_integrity_not_model_evaluation",
        **totals,
        "scan_fraction": fraction,
        "hashes_checked": len(checked),
        "layouts": observed_layouts,
        "answer_files_opened": False,
        "model_calls": 0,
        "limitations": [
            "扫描页类型与渲染日志结构另见生成器回归；本命令仅核对材料、真实页数与证据摘要",
            "不评估模型或规则质量",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "data/v2")
    parser.add_argument("--evidence", type=Path, default=ROOT / "datagen/evidence/v2-generation.json")
    parser.add_argument("--hashes", type=Path, default=ROOT / "datagen/evidence/v2-artifact-sha256.json")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        result = verify(args.root, args.evidence, args.hashes)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = {"status": "failed", "error": str(exc)}
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered)
    print(rendered, end="")
    return int(result["status"] != "generation_artifacts_verified")


if __name__ == "__main__":
    raise SystemExit(main())
