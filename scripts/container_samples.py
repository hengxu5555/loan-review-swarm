"""Build synthetic dev/evolution inside Docker, export no answers to runtime."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from datetime import date
from pathlib import Path


def export_samples(source: Path, output: Path) -> None:
    if output.exists():
        raise ValueError("公开样例输出目录已存在")
    planned: list[tuple[Path, bytes]] = []
    for split, count in (("dev", 20), ("evolution", 6)):
        for index in range(1, count + 1):
            cid = f"{split}-{index:03d}"
            case = source / split / cid
            manifest = case / "manifest.json"
            if any(path.is_symlink() for path in (source, source / split, case, manifest, case / "docs")):
                raise ValueError("生成样例路径不可为链接")
            meta = json.loads(manifest.read_text())
            if meta.get("synthetic") is not True or meta.get("case_id") != cid:
                raise ValueError("生成材料的合成标记或案件编号无效")
            review_date = date.fromisoformat(meta["review_date"]).isoformat()
            files = []
            seen = set()
            for entry in meta["files"]:
                name = entry["file"]
                if not isinstance(name, str) or Path(name).name != name or Path(name).suffix.lower() != ".pdf":
                    raise ValueError("生成材料文件名越界")
                if name in seen:
                    raise ValueError("生成材料文件名重复")
                seen.add(name)
                path = case / "docs" / name
                if path.is_symlink() or not path.is_file():
                    raise ValueError("生成材料不可为链接或非文件")
                content = path.read_bytes()
                digest = hashlib.sha256(content).hexdigest()
                if digest != entry["sha256"]:
                    raise ValueError("生成材料与索引摘要不一致")
                if type(entry["pages"]) is not int or entry["pages"] < 1:
                    raise ValueError("生成材料页数无效")
                planned.append((Path(split) / cid / "docs" / name, content))
                files.append({"file": name, "sha256": digest, "pages": entry["pages"]})
            if not files:
                raise ValueError("生成案件没有材料")
            public = {
                "schema": "synthetic-web-sample-v1", "case_id": cid,
                "synthetic": True, "review_date": review_date, "files": files,
            }
            planned.append((Path(split) / cid / "manifest.json", json.dumps(public, ensure_ascii=False).encode()))
    output.mkdir(parents=True)
    for name, content in planned:
        destination = output / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    from datagen.build import build

    with tempfile.TemporaryDirectory(prefix="lr-public-samples-") as temp:
        source = Path(temp) / "generated"
        build(source, splits=("dev", "evolution"))
        export_samples(source, args.out)
    print("generated 26 synthetic dev/evolution cases; runtime export contains only documents and public metadata")


if __name__ == "__main__":
    main()
