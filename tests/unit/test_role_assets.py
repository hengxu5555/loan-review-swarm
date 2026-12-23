"""Static role/package checks; these are not real-model agent evaluations."""

import shutil
from pathlib import Path

import pytest

from loanreview.harness.roles import ROLE_IDS, build_prompt, load_all, load_role, load_task_graph
from scripts.build_swarm_skill import build, check
from scripts.check_skills import lint
from scripts.trace import collect_evidence, collect_requirements, render

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def asset_root(tmp_path: Path) -> Path:
    for name in ("agents", "skills"):
        shutil.copytree(ROOT / name, tmp_path / name)
    return tmp_path


def test_role_identity_whitelists_and_prompt() -> None:
    """SKL-R1.1 SKL-R2.2: role cards are the sole generated persona source."""
    cards = load_all()
    assert tuple(cards) == ROLE_IDS
    assert len({tool for card in cards.values() for tool in card.tools}) == 25
    assert [card.id for card in cards.values() if card.role_type == "leader"] == ["chief_reviewer"]
    assert "checks_run" not in cards["doc_clerk"].tools
    assert "decision_record" not in cards["payment_reviewer"].tools
    prompt = build_prompt(cards["payment_reviewer"])
    assert cards["payment_reviewer"].body in prompt
    assert "## P3" in prompt
    assert "## 变更记录" not in prompt


def test_clerk_method_preserves_explicit_optional_zero_with_a_source_reference() -> None:
    """AGT-R1.4: an optional amount can carry evidence even when its value is zero."""
    from loanreview.fields.spec import load_spec

    assert not next(f for f in load_spec("credit_approval") if f.key == "used_amount").required
    prompt = build_prompt(load_role("doc_clerk"), inline_skill=True)
    assert "可选字段" in prompt and "明确为零" in prompt and "不得将缺失值补为零" in prompt


def test_clerk_can_group_independent_calls_but_waits_for_receipts():
    prompt = build_prompt(load_role("doc_clerk"), inline_skill=True)
    assert "同一轮" in prompt and "逐份" in prompt
    assert "分类成功" in prompt and "规格返回" in prompt and "提交回执" in prompt
    assert "不得预读全部材料" in prompt


def test_loader_rejects_wrong_id_or_missing_section(asset_root: Path) -> None:
    """SKL-R2.2: malformed role cards cannot silently generate runtime prompts."""
    path = asset_root / "agents/roles/doc_clerk.md"
    original = path.read_text()
    path.write_text(original.replace("id: doc_clerk", "id: chief_reviewer", 1))
    with pytest.raises(ValueError, match="文件名"):
        load_role("doc_clerk", path.parent)
    path.write_text(original.replace("# 边界", "# 遗漏", 1))
    with pytest.raises(ValueError, match="章节"):
        load_role("doc_clerk", path.parent)
    with pytest.raises(ValueError, match="未知角色"):
        load_role("../../etc/passwd", path.parent)


def test_inline_fallback_loads_only_own_method() -> None:
    """SKL-R1.3: explicit SDK fallback preserves role identity and only loads its owner's method."""
    card = load_role("payment_reviewer")
    prompt = build_prompt(card, inline_skill=True)
    assert prompt.count(card.body) == 1
    assert prompt.count("## P1 ") == 1
    assert "## 变更记录" in prompt
    assert '"task_id": "docs"' not in prompt


def test_task_graph_loaded_from_chief_method() -> None:
    """AGT-R4.1: static source defines the six tasks and dependencies, not live-model task obedience."""
    tasks = {task["task_id"]: task for task in load_task_graph()}
    assert tasks["docs"].get("depends_on", []) == []
    assert "非必填项" in tasks["docs"]["content"] and "零值" in tasks["docs"]["content"]
    assert tasks["cond"]["depends_on"] == ["docs"]
    assert tasks["completeness"]["depends_on"] == ["cond"]
    assert tasks["contract"]["depends_on"] == ["docs"]
    assert tasks["payment"]["depends_on"] == ["docs"]
    assert tasks["cond_close"]["depends_on"] == ["completeness", "contract", "payment"]
    assert tasks["cond"]["assignee"] == tasks["cond_close"]["assignee"] == "condition_analyst"
    assert len(tasks["payment"]["reviewer"]) == 2


def test_current_skills_lint_and_generated_assets_are_current() -> None:
    """SKL-R1.1 SKL-R1.2 SKL-R1.4 SKL-R1.5 SKL-R2.1 SKL-R2.2."""
    assert lint(ROOT) == []
    assert check(ROOT / "agents/roles", ROOT / "agents/protocol.md", ROOT / "skills/loan-disbursement-review") == []


def test_lint_rejects_skill_tool_escalation_and_oversize(asset_root: Path) -> None:
    """SKL-R1.1 SKL-R1.2: denied MCP tools and oversized methods fail lint."""
    path = asset_root / "skills/lr-doc-clerk/SKILL.md"
    text = path.read_text().replace("allowed_tools:", "allowed_tools:", 1)
    text = text.replace("[case_overview,", "[decision_record, case_overview,", 1)
    path.write_text(text + "\n" + "长" * 6001)
    errors = lint(asset_root)
    assert any("decision_record" in error for error in errors)
    assert any("6000" in error for error in errors)


def test_build_check_detects_drift_without_writing(asset_root: Path) -> None:
    """SKL-R2.2: check detects persona/protocol drift without changing files."""
    out = asset_root / "skills/loan-disbursement-review"
    role = out / "roles/doc_clerk.md"
    role.write_text(role.read_text() + "\n手改\n")
    before = role.read_bytes()
    assert check(asset_root / "agents/roles", asset_root / "agents/protocol.md", out)
    assert role.read_bytes() == before
    build(asset_root / "agents/roles", asset_root / "agents/protocol.md", out)
    assert check(asset_root / "agents/roles", asset_root / "agents/protocol.md", out) == []


def test_trace_counts_docstring_and_fixture_links_only(tmp_path: Path) -> None:
    """SKL-R2.2: trace links evidence, without asserting execution or model quality."""
    req = tmp_path / "specs/example/requirements.md"
    req.parent.mkdir(parents=True)
    req.write_text("## SKL-R2 生成\n1. 一致\n2. 其他\n", encoding="utf-8")
    test = tmp_path / "tests/unit/test_example.py"
    test.parent.mkdir(parents=True)
    test.write_text('def test_link():\n    """SKL-R2.1"""\n    text = "SKL-R2.2"\n', encoding="utf-8")
    fixture = tmp_path / "evals/cases/agent/doc/example.yaml"
    fixture.parent.mkdir(parents=True)
    fixture.write_text("req: [SKL-R2.1]\nscenario: synthetic\n", encoding="utf-8")
    requirements = collect_requirements(tmp_path)
    evidence = collect_evidence(tmp_path)
    assert set(requirements) == {"SKL-R2.1", "SKL-R2.2"}
    assert len(evidence["SKL-R2.1"]) == 2
    assert "SKL-R2.2" not in evidence
    report = render(requirements, evidence)
    assert "未挂接" in report
    assert "不代表测试通过" in report
