"""Count explicitly inventoried source lines; report provenance limits without certifying authorship."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".css", ".sh"}


def inventory(root: Path = ROOT) -> dict:
    manifest = json.loads((root / "deploy/oss/provenance.json").read_text())
    generated = set(manifest["generated"])
    third_party = set(manifest["declared_third_party"])
    paths = {
        path
        for folder in manifest["repository_code_roots"]
        for path in (root / folder).rglob("*")
        if path.is_file() and not path.is_symlink() and path.suffix in EXTENSIONS and "__pycache__" not in path.parts
    }
    rows = []
    for path in sorted(paths):
        name = path.relative_to(root).as_posix()
        category = (
            "generated" if name in generated else ("declared_third_party" if name in third_party else "repository")
        )
        lines = path.read_text(encoding="utf-8").splitlines()
        code = sum(bool(line.strip()) and not line.lstrip().startswith(("#", "//", "/*", "*", "*/")) for line in lines)
        rows.append({"path": name, "category": category, "physical": len(lines), "nonblank_noncomment": code})
    totals = {
        category: sum(row["nonblank_noncomment"] for row in rows if row["category"] == category)
        for category in ("repository", "generated", "declared_third_party")
    }
    denominator = totals["repository"] + totals["declared_third_party"]
    return {
        "method": "physical lines excluding blank/comment-only lines; multiline string/docstrings count",
        "totals": totals,
        "files": rows,
        "declared_third_party_ratio": totals["declared_third_party"] / denominator if denominator else None,
        "authorship_verified": False,
        "competition_ratio_certified": False,
        "limitations": manifest["limitations"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = inventory()
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
