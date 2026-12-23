"""Run detect-secrets on selected source bytes, with offline verification and redacted output."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__ in {None, ""}:
    from source_scan import source_bytes, summarize
else:
    from scripts.source_scan import source_bytes, summarize


def reviewed_values(root: Path) -> set[tuple[str, str, str, str]]:
    path = root / ".secrets.baseline"
    if path.is_symlink():
        raise ValueError("秘密扫描基线不能为符号链接")
    if not path.exists():
        return set()
    baseline = json.loads(path.read_text(encoding="utf-8"))
    if set(baseline) != {"version", "results"} or not isinstance(baseline["results"], dict):
        raise ValueError("秘密扫描基线格式不合法")
    allowed = set()
    required = {"type", "hashed_secret", "line_number", "is_secret", "is_verified", "reason", "line_sha256"}
    reasons = {"synthetic_artifact_sha256", "reproducibility_sha256", "uscc_alphabet", "synthetic_test_value",
               "public_source_digest"}
    for filename, entries in baseline["results"].items():
        if Path(filename).is_absolute() or ".." in Path(filename).parts or not isinstance(entries, list):
            raise ValueError("秘密扫描基线文件名不合法")
        for item in entries:
            if (set(item) != required or item["is_secret"] is not False or item["is_verified"] is not False
                    or item["reason"] not in reasons or not re.fullmatch(r"[a-f0-9]{40}", item["hashed_secret"])
                    or not re.fullmatch(r"[a-f0-9]{64}", item["line_sha256"])):
                raise ValueError("秘密扫描基线须逐条记录已审非秘密值")
            allowed.add((filename, item["type"], item["hashed_secret"], item["line_sha256"]))
    return allowed


def check(root: Path, files: list[str] | None = None, *, tracked: bool = False) -> dict:
    from detect_secrets.core.scan import scan_file
    from detect_secrets.settings import default_settings

    root = root.resolve()
    allowed = reviewed_values(root)
    reviewed_count = 0
    items = []
    with default_settings() as settings:
        # Verification can contact credential providers. This scanner only performs local detection.
        settings.disable_filters("detect_secrets.filters.common.is_ignored_due_to_verification_policies")
        for name, content, reason in source_bytes(root, files, tracked=tracked):
            if name == ".secrets.baseline":
                items.append({"file": name, "status": "validated_configuration", "matches": []})
                continue
            if content is None:
                items.append({"file": name, "status": "excluded", "reason": reason, "matches": []})
                continue
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError:
                text = "\0"
            if "\0" in text:
                items.append({"file": name, "status": "binary_not_scanned", "matches": []})
                continue
            # File scanning preserves detect-secrets' contextual filters; scan_line uses
            # eager entropy detection and would label ordinary short values as secrets.
            matches_by_line: dict[int, set[str]] = {}
            with TemporaryDirectory(prefix="loanreview-source-scan-") as directory:
                temporary = Path(directory) / Path(name).name
                temporary.write_bytes(content)
                for secret in scan_file(str(temporary)):
                    line = text.splitlines()[secret.line_number - 1]
                    line_hash = sha256(line.encode("utf-8")).hexdigest()
                    if (name, secret.type, secret.secret_hash, line_hash) in allowed:
                        reviewed_count += 1
                        continue
                    matches_by_line.setdefault(secret.line_number, set()).add(secret.type)
            matches = [{"line": number, "detector_types": sorted(types)}
                       for number, types in sorted(matches_by_line.items())]
            items.append({"file": name, "status": "blocked" if matches else "clean", "matches": matches})
    result = summarize(items, files=files, tracked=tracked)
    result.update({"detector": "detect-secrets", "version": version("detect-secrets"),
                   "network_verification": False, "reviewed_false_positive_count": reviewed_count,
                   "findings_count": sum(len(item["matches"]) for item in items)})
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--tracked", action="store_true", help="Scan tracked worktree sources for CI")
    parser.add_argument("files", nargs="*")
    args = parser.parse_args()
    try:
        result = check(args.root, args.files or None, tracked=args.tracked)
    except (ValueError, OSError, subprocess.CalledProcessError, ImportError):
        print(json.dumps({"status": "not_verified", "message": "Source selection or detect-secrets unavailable"}))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"text_scan_clean": 0, "blocked": 1, "not_verified": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
