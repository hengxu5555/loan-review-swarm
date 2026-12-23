"""Generate the team Skill from canonical role cards; --check never writes."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import yaml

from loanreview.harness.roles import REPO, RoleCard, load_all, sections, split_frontmatter

TEAM = REPO / "skills/loan-disbursement-review"


def protocol_section(protocol: str, number: int) -> str:
    match = re.search(rf"^## P{number}\b.*?(?=^## P\d+\b|\Z)", protocol, re.MULTILINE | re.DOTALL)
    if not match:
        raise ValueError(f"协议缺少 P{number}")
    return match.group().strip()


def render_role(card: RoleCard, protocol: str) -> str:
    parts = sections(card.body)
    identity = parts["身份"] + "\n\n" + parts.get("负责的检查项", "")
    success = parts.get("目标与成功标准", parts["停止条件"])
    output = protocol_section(protocol, 2)
    if card.role_type == "leader":
        output += "\n\n" + protocol_section(protocol, 5) + "\n\n" + protocol_section(protocol, 6)
    # Embedded protocol headings must not create additional top-level role sections.
    output = re.sub(r"^## ", "### ", output, flags=re.MULTILINE)
    return (
        f"# {card.display_name}\n\n<!-- Generated from agents/roles/{card.id}.md; do not edit. -->\n\n"
        f"## Identity\n\n{identity.strip()}\n\n"
        f"## Success Criteria\n\n{success}\n\n"
        f"## Boundary\n\n{parts['边界']}\n\nMCP 工具白名单：{', '.join(card.tools)}。\n\n"
        f"## Output Schema\n\n{output}\n\n"
        f"## Inline Persona for Teammate\n\n{card.body}\n"
    )


def generated(roles_dir: Path, protocol: Path, out: Path) -> dict[str, str]:
    cards = load_all(roles_dir)
    protocol_text = protocol.read_text(encoding="utf-8").strip()
    head, body = split_frontmatter((out / "SKILL.md").read_text(encoding="utf-8"), out / "SKILL.md")
    head["roles"] = [
        {"id": card.id, "purpose": card.desc, "skills": card.skills, "tools": card.tools} for card in cards.values()
    ]
    content = {f"roles/{card.id}.md": render_role(card, protocol_text) for card in cards.values()}
    content["SKILL.md"] = "---\n" + yaml.safe_dump(head, allow_unicode=True, sort_keys=False) + "---\n\n" + body + "\n"
    content["references/protocol.md"] = protocol_text + "\n"
    return content


def build(roles_dir: Path, protocol: Path, out: Path) -> None:
    content = generated(roles_dir, protocol, out)
    for relative, text in content.items():
        path = out / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for path in (out / "roles").glob("*.md"):
        if f"roles/{path.name}" not in content:
            path.unlink()


def check(roles_dir: Path, protocol: Path, out: Path) -> list[str]:
    try:
        content = generated(roles_dir, protocol, out)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        return [str(exc)]
    errors = []
    for relative, expected in content.items():
        path = out / relative
        if not path.is_file() or path.read_text(encoding="utf-8") != expected:
            errors.append(f"{path}: 缺失或与角色卡/协议不同；运行 make build-skill")
    for path in (out / "roles").glob("*.md"):
        if f"roles/{path.name}" not in content:
            errors.append(f"{path}: 不是当前六角色的生成文件")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roles-dir", type=Path, default=REPO / "agents/roles")
    parser.add_argument("--protocol", type=Path, default=REPO / "agents/protocol.md")
    parser.add_argument("--out", type=Path, default=TEAM)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        errors = check(args.roles_dir, args.protocol, args.out)
        for error in errors:
            print(error)
        if not errors:
            print("六角色团队 Skill 与角色卡、协议一致（静态校验）。")
        return int(bool(errors))
    build(args.roles_dir, args.protocol, args.out)
    print(f"已生成 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
