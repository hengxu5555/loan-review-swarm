"""Check staged or explicitly named text files against an uncommitted local terms list."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

if __package__ in {None, ""}:
    from source_scan import source_bytes, summarize
else:
    from scripts.source_scan import source_bytes, summarize


def load_terms(path: Path) -> list[str]:
    if not path.is_file() or path.is_symlink():
        raise ValueError("本地禁用词名单未配置；请用 --terms 或 LR_FORBIDDEN_TERMS 指向非入库文本文件")
    terms = list(
        dict.fromkeys(
            line.strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )
    )
    if not terms:
        raise ValueError("本地禁用词名单为空，不能将未配置当作检查通过")
    return terms


def scan_text(name: str, content: bytes, terms: list[str]) -> dict:
    # Report locations and ordinal IDs, never echo a forbidden phrase or line.
    safe_name = name
    for term in terms:
        safe_name = safe_name.replace(term, "[forbidden]")
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return {"file": safe_name, "status": "binary_not_scanned", "matches": []}
    if "\x00" in text:
        return {"file": safe_name, "status": "binary_not_scanned", "matches": []}
    matches = [
        {"line": number, "term_ids": [index + 1 for index, term in enumerate(terms) if term in line]}
        for number, line in enumerate(text.splitlines(), 1)
        if any(term in line for term in terms)
    ]
    return {"file": safe_name, "status": "blocked" if matches else "clean", "matches": matches}


def check(root: Path, terms_path: Path, files: list[str] | None = None, *, tracked: bool = False) -> dict:
    root = root.resolve()
    # Check the index before loading the list so a private dictionary cannot be published.
    resolved_terms = terms_path.resolve()
    if resolved_terms.is_relative_to(root):
        indexed = subprocess.run(
            ["git", "ls-files", "--error-unmatch", "--", resolved_terms.relative_to(root).as_posix()],
            cwd=root, capture_output=True, check=False,
        )
        if indexed.returncode == 0:
            raise ValueError("私有词表已入库或暂存；须移出版本管理后重新检查")
    terms = load_terms(terms_path)
    results = []
    for name, content, reason in source_bytes(root, files, tracked=tracked):
        if content is None:
            safe_name = name
            for term in terms:
                safe_name = safe_name.replace(term, "[forbidden]")
            results.append({"file": safe_name, "status": "excluded", "reason": reason, "matches": []})
        else:
            results.append(scan_text(name, content, terms))
    return summarize(results, files=files, tracked=tracked)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--terms",
        type=Path,
        default=Path(os.environ.get("LR_FORBIDDEN_TERMS", "~/.config/loanreview/forbidden_terms.txt")).expanduser(),
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--tracked", action="store_true", help="检查已跟踪文件的工作区版本，适用于 CI")
    parser.add_argument("files", nargs="*")
    args = parser.parse_args()
    try:
        result = check(args.root.resolve(), args.terms.expanduser(), args.files or None, tracked=args.tracked)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        # OS errors can include private names, so emit only our fixed configuration messages.
        message = str(error) if isinstance(error, ValueError) else "文件或暂存区读取失败"
        print(json.dumps({"status": "not_verified", "message": message}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"text_scan_clean": 0, "blocked": 1, "not_verified": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
