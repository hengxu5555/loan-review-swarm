"""Review SDK method experiences and explicitly copy approved imports into the repo."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

from loanreview.harness.roles import REPO
from scripts.install_skills import backup_path, package_names, reject_symlinks


def validated(path: Path, name: str) -> dict:
    reject_symlinks(path)
    if path.stat().st_size > 1024 * 1024:
        raise ValueError(f"{path}: 经验文件超过 1 MiB")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("skill_id") != name or not isinstance(payload.get("entries"), list):
        raise ValueError(f"{path}: 不是该 Skill 的 SDK EvolutionLog")
    ids = set()
    for entry in payload["entries"]:
        if not isinstance(entry, dict) or any(
            not isinstance(entry.get(key), str) or not entry[key].strip()
            for key in ("id", "source", "timestamp", "context")
        ):
            raise ValueError(f"{path}: 经验必须保留 id/source/timestamp/context")
        if entry["id"] in ids:
            raise ValueError(f"{path}: 重复经验 ID")
        ids.add(entry["id"])
        change = entry.get("change")
        if (
            not isinstance(change, dict)
            or change.get("action") != "append"
            or change.get("target") != "body"
            or change.get("section") not in {"Instructions", "Examples", "Troubleshooting", "Workflow", "Collaboration"}
            or not isinstance(change.get("content"), str)
            or not 1 <= len(change["content"]) <= 6000
        ):
            raise ValueError(f"{path}: 仅回写追加式方法/表述经验；不接受脚本、身份、权限或替换正文")
        if not isinstance(entry.get("applied"), bool):
            raise ValueError(f"{path}: 缺少 SDK applied 布尔字段")
    return payload


def pull(
    source: Path,
    root: Path = REPO,
    *,
    apply: bool = False,
    reviewer: str = "",
    expected_digest: str = "",
) -> dict:
    """Applied means incorporated by SDK, not proof of human approval; require separate import review."""
    source, root = source.expanduser().absolute(), root.absolute()
    reject_symlinks(source)
    if not source.is_dir():
        raise ValueError("source 必须是现有运行时 skills 目录")
    items = []
    contents: dict[str, str] = {}
    for name in package_names(root):
        path = source / name / "evolutions.json"
        if not path.exists():
            continue
        payload = validated(path, name)
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        contents[name] = text
        current = root / "skills" / name / "evolutions.json"
        reject_symlinks(current)
        reject_symlinks(current.with_name("evolution-imports.jsonl"))
        before = json.loads(current.read_text()) if current.exists() else {}
        if current.exists() and before == payload:
            continue
        old = {entry["id"]: entry for entry in before.get("entries", [])}
        fresh = {entry["id"]: entry for entry in payload["entries"]}
        if not set(old) <= set(fresh) or any(old[key] != fresh[key] for key in old):
            raise ValueError(f"{name}: 源经验删除或改写了仓库现有记录；请人工合并，不自动覆盖")
        items.append(
            {
                "skill": name,
                "entries": len(fresh),
                "added": sorted(set(fresh) - set(old)),
                "sha256": hashlib.sha256(text.encode()).hexdigest(),
                "preview": payload,
            }
        )
    digest = hashlib.sha256(json.dumps(contents, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    result = {
        "mode": "apply" if apply else "dry-run",
        "source": str(source),
        "digest": digest,
        "items": items,
        "count": len(items),
        "backups": [],
        "limitations": [
            "SDK applied 不是人工批准凭据；回写需另行明确人工审阅。",
            "仅保存方法经验文件，不改 SKILL.md、规则、口径、角色或工具权限。",
        ],
    }
    if not apply:
        return result
    if not reviewer.strip() or len(reviewer.strip()) > 80 or expected_digest != digest:
        raise ValueError("实际回写需 reviewer 和与预览一致的 expected_digest；来源变更后必须重新审阅")
    for item in items:
        directory = root / "skills" / item["skill"]
        target = directory / "evolutions.json"
        if target.exists():
            backup = backup_path(target)
            shutil.copy2(target, backup)
            result["backups"].append(str(backup))
        target.write_text(contents[item["skill"]], encoding="utf-8")
        receipt = {
            "reviewer": reviewer.strip(),
            "reviewed_at": datetime.now(UTC).isoformat(),
            "source": str(source),
            "source_sha256": item["sha256"],
            "preview_digest": digest,
            "kind": "operator_import_review",
            "added_ids": item["added"],
        }
        log = directory / "evolution-imports.jsonl"
        reject_symlinks(log)
        with log.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(receipt, ensure_ascii=False) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="运行时 skills 目录")
    parser.add_argument("--root", type=Path, default=REPO)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--reviewer", default="")
    parser.add_argument("--expected-digest", default="")
    args = parser.parse_args()
    result = pull(
        args.source, args.root, apply=args.apply, reviewer=args.reviewer, expected_digest=args.expected_digest
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
