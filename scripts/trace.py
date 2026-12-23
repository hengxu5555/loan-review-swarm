"""List spec-to-test/fixture links without mistaking a link for a passing run."""

from __future__ import annotations

import argparse
import ast
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
REQ = re.compile(r"\b[A-Z][A-Z0-9]*-R\d+\.\d+\b")


def collect_requirements(root: Path) -> dict[str, str]:
    result = {}
    for path in sorted((root / "specs").glob("**/requirements.md")):
        group = None
        for line in path.read_text(encoding="utf-8").splitlines():
            heading = re.match(r"^#{1,6}\s+([A-Z][A-Z0-9]*-R\d+)\b", line)
            if heading:
                group = heading.group(1)
            elif line.startswith("#"):
                group = None
            item = re.match(r"^(\d+)\.\s+(.+)", line)
            if group and item:
                key = f"{group}.{item.group(1)}"
                if key in result:
                    raise ValueError(f"重复需求 ID {key}：{path}")
                result[key] = item.group(2).strip()
    return result


def fixture_reqs(value: Any) -> set[str]:
    result: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "req":
                result.update(REQ.findall(str(item)))
            elif isinstance(item, (dict, list)):
                result.update(fixture_reqs(item))
    elif isinstance(value, list):
        for item in value:
            result.update(fixture_reqs(item))
    return result


def collect_evidence(root: Path) -> dict[str, list[str]]:
    evidence: dict[str, list[str]] = defaultdict(list)
    for path in sorted((root / "tests").glob("**/test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                for req in sorted(set(REQ.findall(ast.get_docstring(node) or ""))):
                    evidence[req].append(f"{path.relative_to(root)}:{node.lineno} `{node.name}`")
    # Only explicit eval scenario definitions; never open data/* or sealed test-split artifacts.
    for path in sorted((root / "evals/cases").glob("**/*.yaml")):
        if "test" in path.relative_to(root / "evals/cases").parts:
            continue
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
        for req in sorted(fixture_reqs(value)):
            evidence[req].append(f"{path.relative_to(root)} `req`（场景定义）")
    return dict(evidence)


def render(requirements: dict[str, str], evidence: dict[str, list[str]]) -> str:
    linked = sum(bool(evidence.get(key)) for key in requirements)
    lines = [
        "# 需求证据索引",
        "",
        f"规格条目 {len(requirements)}；已挂接 {linked}；未挂接 {len(requirements) - linked}。",
        "",
        "这里的挂接仅说明测试函数 docstring 或评测场景 req 引用了需求 ID，"
        "不代表测试通过、真实模型达标或 WorkSwarm 已验收。",
        "本命令不读取 data/test，不运行任何模型或业务评测。",
        "",
        "| 需求 | 内容 | 挂接证据 |",
        "|---|---|---|",
    ]
    for key, description in requirements.items():
        sources = "<br>".join(evidence.get(key, [])) or "未挂接"
        lines.append(f"| {key} | {description.replace('|', '/')} | {sources} |")
    unknown = sorted(set(evidence) - set(requirements))
    if unknown:
        lines.extend(["", "## 未找到对应规格的引用", "", *[f"- {key}" for key in unknown]])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    requirements = collect_requirements(args.root)
    evidence = collect_evidence(args.root)
    text = render(requirements, evidence)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"需求索引已写入 {args.out}；挂接不代表已通过验收。")
    else:
        print(text, end="")
    return int(not requirements or bool(set(evidence) - set(requirements)))


if __name__ == "__main__":
    raise SystemExit(main())
