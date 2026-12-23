"""Lint the seven current Skill packages; legacy debug Skills are excluded."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import yaml

from loanreview.harness.roles import REPO, load_all, load_task_graph, split_frontmatter

TEAM = "loan-disbursement-review"
ROLE_SECTIONS = ("Identity", "Success Criteria", "Boundary", "Output Schema", "Inline Persona for Teammate")


def read_skill(path: Path, errors: list[str]) -> tuple[dict[str, object], str] | None:
    try:
        head, body = split_frontmatter(path.read_text(encoding="utf-8"), path)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        errors.append(str(exc))
        return None
    for key in ("name", "description", "version"):
        if not isinstance(head.get(key), str) or not str(head[key]).strip():
            errors.append(f"{path}: 缺少非空 {key}")
    if head.get("name") != path.parent.name:
        errors.append(f"{path}: name 与目录名不同")
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][a-zA-Z0-9.-]+)?", str(head.get("version", ""))):
        errors.append(f"{path}: version 必须为语义版本号")
    if len(body) > 6000:
        errors.append(f"{path}: 正文 {len(body)} 字符，超过 6000")
    if not re.search(r"^## 变更记录\s*$", body, re.MULTILINE):
        errors.append(f"{path}: 缺少变更记录章节")
    return head, body


def headings(path: Path, required: tuple[str, ...], errors: list[str], exact: bool = False) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(str(exc))
        return ""
    actual = re.findall(r"^## (.+)$", text, re.MULTILINE)
    if (exact and tuple(actual) != required) or any(item not in actual for item in required):
        errors.append(f"{path}: 章节应包含 {required}，实际 {actual}")
    return text


def lint(root: Path = REPO) -> list[str]:
    errors: list[str] = []
    try:
        cards = load_all(root / "agents/roles")
        load_task_graph(root / "skills/lr-chief/SKILL.md")
    except (ValueError, OSError, yaml.YAMLError) as exc:
        return [str(exc)]
    names = [skill for card in cards.values() for skill in card.skills]
    if len(set(names)) != 6:
        errors.append("六角色必须有六个不同的角色 Skill")
    for card in cards.values():
        path = root / "skills" / card.skills[0] / "SKILL.md"
        result = read_skill(path, errors)
        if result is None:
            continue
        head, body = result
        allowed = head.get("allowed_tools")
        if not isinstance(allowed, list) or any(not isinstance(item, str) for item in allowed):
            errors.append(f"{path}: allowed_tools 必须为工具名列表")
        else:
            extra = set(allowed) - set(card.tools)
            if extra:
                errors.append(f"{path}: allowed_tools 越权 {sorted(extra)}")
            if len(allowed) != len(set(allowed)):
                errors.append(f"{path}: allowed_tools 重复")
        examples = re.findall(r"```json\s*\n(.*?)\n```", body, re.DOTALL)
        valid = False
        for example in examples:
            try:
                value = json.loads(example)
                valid = valid or (isinstance(value, dict) and bool(value))
            except ValueError:
                errors.append(f"{path}: 工具调用示例不是有效 JSON")
        if not valid:
            errors.append(f"{path}: 缺少完整 JSON 工具调用示例")
    team = root / "skills" / TEAM
    result = read_skill(team / "SKILL.md", errors)
    if result:
        head, _ = result
        if head.get("kind") != "swarm-skill":
            errors.append(f"{team}: kind 必须为 swarm-skill")
        role_data = head.get("roles")
        expected = [
            {"id": card.id, "purpose": card.desc, "skills": card.skills, "tools": card.tools} for card in cards.values()
        ]
        if role_data != expected:
            errors.append(f"{team}: roles 与角色卡不一致")
    for card in cards.values():
        headings(team / "roles" / f"{card.id}.md", ROLE_SECTIONS, errors, exact=True)
    workflow = headings(team / "workflow.md", ("Overview", "Detailed Steps", "Acceptance Criteria"), errors)
    overview = workflow.split("## Overview", 1)[-1].split("## Detailed Steps", 1)[0]
    if "```mermaid" not in overview:
        errors.append(f"{team}/workflow.md: Overview 缺少 mermaid")
    headings(team / "bind.md", ("Resource Constraints", "Behavioral Constraints", "Failure Handling"), errors)
    try:
        deps = yaml.safe_load((team / "dependencies.yaml").read_text(encoding="utf-8"))
        if not isinstance(deps, dict):
            raise ValueError("dependencies 必须为映射")
        for kind in ("skills", "tools"):
            entries = deps.get(kind)
            if not isinstance(entries, list) or not entries:
                raise ValueError(f"dependencies.{kind} 必须为非空列表")
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("required"), bool):
                    raise ValueError(f"dependencies.{kind} 每项需 required 布尔值")
                if any(not isinstance(entry.get(key), str) or not entry[key].strip() for key in ("name", "purpose")):
                    raise ValueError(f"dependencies.{kind} 每项需 name/purpose")
        if {entry["name"] for entry in deps["skills"]} != set(names):
            errors.append(f"{team}: dependencies.skills 必须引用当前六个角色 Skill")
        if {entry["name"] for entry in deps["tools"]} != {"lr"}:
            errors.append(f"{team}: dependencies.tools 必须引用 MCP 服务 lr")
    except (OSError, ValueError, yaml.YAMLError) as exc:
        errors.append(f"{team}/dependencies.yaml: {exc}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO)
    args = parser.parse_args()
    errors = lint(args.root)
    for error in errors:
        print(error)
    if not errors:
        print("七个当前 Skill 静态结构通过；legacy 兼容包未计入，不代表模型行为已验收。")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
