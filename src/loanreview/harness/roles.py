"""Load the shared six-role contract without importing a model runtime."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

REPO = Path(__file__).resolve().parents[3]
ROLES_DIR = REPO / "agents" / "roles"
PROTOCOL = REPO / "agents" / "protocol.md"
ROLE_IDS = (
    "chief_reviewer",
    "doc_clerk",
    "condition_analyst",
    "completeness_reviewer",
    "contract_reviewer",
    "payment_reviewer",
)
ROLE_SKILLS = {
    "chief_reviewer": "lr-chief",
    "doc_clerk": "lr-doc-clerk",
    "condition_analyst": "lr-condition",
    "completeness_reviewer": "lr-completeness",
    "contract_reviewer": "lr-contract",
    "payment_reviewer": "lr-payment",
}
REQUIRED_SECTIONS = ("身份", "工具", "工作步骤", "边界", "停止条件")


def split_frontmatter(text: str, path: Path) -> tuple[dict[str, object], str]:
    """Parse a complete YAML frontmatter block, not an arbitrary body delimiter."""
    match = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)(.*)\Z", text, re.DOTALL)
    if not match:
        raise ValueError(f"{path}: 缺少完整 YAML 头")
    head = yaml.safe_load(match.group(1))
    if not isinstance(head, dict):
        raise ValueError(f"{path}: YAML 头必须为映射")
    return head, match.group(2).strip()


def sections(body: str) -> dict[str, str]:
    """Return top-level sections, accepting explanatory suffixes in headings."""
    headings = list(re.finditer(r"^# ([^\n]+)$", body, re.MULTILINE))
    result: dict[str, str] = {}
    for index, heading in enumerate(headings):
        title = re.split(r"[（(]", heading.group(1), maxsplit=1)[0].strip()
        if title in result:
            raise ValueError(f"重复章节：{title}")
        end = headings[index + 1].start() if index + 1 < len(headings) else len(body)
        result[title] = body[heading.end() : end].strip()
    return result


class RoleCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    display_name: str = Field(min_length=1)
    role_type: Literal["leader", "teammate"]
    model: Literal["main", "reader"]
    max_iterations: int = Field(ge=5, le=200)
    tools: list[str] = Field(min_length=1)
    skills: list[str] = Field(min_length=1, max_length=1)
    body: str = Field(min_length=1, max_length=2500)

    @field_validator("tools", "skills")
    @classmethod
    def identifiers(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)) or any(not re.fullmatch(r"[a-z][a-z0-9_-]*", item) for item in value):
            raise ValueError("工具/Skill 名须唯一且为无前缀标识符")
        if any(item.startswith("mcp_") for item in value):
            raise ValueError("角色卡工具使用无 MCP 前缀的名称")
        return value

    @property
    def desc(self) -> str:
        return sections(self.body)["身份"].splitlines()[0].split("。", 1)[0] + "。"


def load_role(role_id: str, roles_dir: Path | None = None) -> RoleCard:
    if role_id not in ROLE_IDS:
        raise ValueError(f"未知角色：{role_id}")
    path = (roles_dir or ROLES_DIR) / f"{role_id}.md"
    head, body = split_frontmatter(path.read_text(encoding="utf-8"), path)
    card = RoleCard.model_validate({**head, "body": body})
    if card.id != role_id:
        raise ValueError(f"{path}: id={card.id} 与文件名不一致")
    parsed = sections(body)
    missing = [name for name in REQUIRED_SECTIONS if not parsed.get(name)]
    if missing or not (parsed.get("负责的检查项") or parsed.get("目标与成功标准")):
        raise ValueError(f"{path}: 缺少章节 {missing} 或负责的检查项/目标与成功标准")
    order = list(parsed)
    if [order.index(name) for name in REQUIRED_SECTIONS] != sorted(order.index(name) for name in REQUIRED_SECTIONS):
        raise ValueError(f"{path}: 章节顺序错误")
    responsibility = "负责的检查项" if "负责的检查项" in parsed else "目标与成功标准"
    if not order.index("身份") < order.index(responsibility) < order.index("工具"):
        raise ValueError(f"{path}: 目标章节应在身份与工具之间")
    if card.skills != [ROLE_SKILLS[role_id]]:
        raise ValueError(f"{path}: 角色只加载自身 Skill {ROLE_SKILLS[role_id]}")
    return card


def load_all(roles_dir: Path | None = None) -> dict[str, RoleCard]:
    directory = roles_dir or ROLES_DIR
    actual = {path.stem for path in directory.glob("*.md")}
    if actual != set(ROLE_IDS):
        raise ValueError(
            f"{directory}: 必须恰好包含六角色；缺少 {set(ROLE_IDS) - actual}，多出 {actual - set(ROLE_IDS)}"
        )
    cards = {role_id: load_role(role_id, directory) for role_id in ROLE_IDS}
    leaders = [card.id for card in cards.values() if card.role_type == "leader"]
    if leaders != ["chief_reviewer"]:
        raise ValueError(f"必须且只能有主审 leader，实际 {leaders}")
    return cards


def protocol_md(protocol: Path | None = None) -> str:
    return (protocol or PROTOCOL).read_text(encoding="utf-8").strip()


def build_prompt(
    card: RoleCard,
    protocol: Path | None = None,
    *,
    inline_skill: bool = False,
    skills_dir: Path | None = None,
) -> str:
    """Role/protocol source stays canonical; inline only the owner's method as an explicit SDK fallback."""
    prompt = f"{card.body}\n\n---\n\n{protocol_md(protocol)}"
    if inline_skill:
        path = (skills_dir or REPO / "skills") / card.skills[0] / "SKILL.md"
        head, body = split_frontmatter(path.read_text(encoding="utf-8"), path)
        if head.get("name") != card.skills[0]:
            raise ValueError(f"{path}: Skill 名称与角色绑定不一致")
        prompt += f"\n\n---\n\n# 本角色方法（SDK 显式内联回退）\n\n{body}"
    return prompt


def load_task_graph(skill_path: Path | None = None) -> list[dict[str, Any]]:
    """Read the task graph from the chief's Skill; never maintain a second graph."""
    path = skill_path or REPO / "skills/lr-chief/SKILL.md"
    _, body = split_frontmatter(path.read_text(encoding="utf-8"), path)
    graphs = []
    for block in re.findall(r"```json\s*\n(.*?)\n```", body, re.DOTALL):
        value = json.loads(block)
        if isinstance(value, dict) and "tasks" in value:
            graphs.append(value["tasks"])
    if len(graphs) != 1 or not isinstance(graphs[0], list):
        raise ValueError(f"{path}: 必须恰有一个 tasks JSON 数组")
    tasks = graphs[0]
    expected = {"docs", "cond", "completeness", "contract", "payment", "cond_close"}
    if len(tasks) != 6 or any(not isinstance(task, dict) for task in tasks):
        raise ValueError(f"{path}: 必须有六个任务对象")
    ids = {task.get("task_id") for task in tasks}
    if ids != expected:
        raise ValueError(f"{path}: 六任务 ID 不匹配")
    completed: set[str] = set()
    pending = {task["task_id"]: task for task in tasks}
    for task in tasks:
        if task.get("assignee") not in ROLE_IDS or task.get("assignee") == "chief_reviewer":
            raise ValueError(f"{path}: 任务 assignee 必须是团队成员")
        deps = task.get("depends_on", [])
        if not isinstance(deps, list) or any(dep not in ids or dep == task["task_id"] for dep in deps):
            raise ValueError(f"{path}: 任务依赖无效")
        if not isinstance(task.get("content"), str) or "【任务】" not in task["content"]:
            raise ValueError(f"{path}: 任务 content 缺少 P1 格式")
    while pending:
        ready = {key for key, task in pending.items() if set(task.get("depends_on", [])) <= completed}
        if not ready:
            raise ValueError(f"{path}: 任务依赖存在循环")
        completed.update(ready)
        pending = {key: task for key, task in pending.items() if key not in ready}
    return tasks
