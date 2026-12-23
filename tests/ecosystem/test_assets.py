"""WS5 local assertions; no Hub, external models, or sealed data."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "ecosystem/assets"
NAMES = {
    "loan-disbursement-review",
    "loan-review-mcp",
    "corporate-loan-review-team",
    "strict-confirm-rail",
    "cn-amount-date-check",
    "evidence-grounded-extraction",
    "credit-approval-conditions",
    "loan-document-clerk",
    "payment-purpose-reviewer",
    "evidence-doc-reader",
}


def module(asset, script):
    spec = importlib.util.spec_from_file_location(script, ASSETS / asset / "scripts" / (script + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[script] = mod
    spec.loader.exec_module(mod)
    return mod


def test_six_complete_packages_and_canonical_copies():
    from ecosystem.validate import validate

    assert validate(ROOT) == []
    assert {p.name for p in ASSETS.iterdir() if p.is_dir()} == NAMES
    assert (ASSETS / "loan-disbursement-review/scripts/workflow.py").read_bytes() == (
        ROOT / "flows/loan_review.py"
    ).read_bytes()
    assert (ROOT / "skills/loan-disbursement-review/scripts/workflow.py").read_bytes() == (
        ROOT / "flows/loan_review.py"
    ).read_bytes()


def test_amount_and_calendar_boundaries():
    from datetime import date
    from decimal import Decimal

    api = module("cn-amount-date-check", "amount_date")
    assert api.parse_amount("人民币壹亿贰仟叁佰万元零伍分") == Decimal("123000000.05")
    assert api.parse_amount("壹佰元整") == Decimal("100.00")
    assert api.amounts_match("100.01", "壹佰元零壹分") is True
    assert api.amounts_match("100", "壹佰元零壹分") is False
    for invalid in (
        "",
        "NaN",
        "1.001",
        "1,00",
        "壹佰贰元",
        "壹万贰元",
        "壹壹元",
        "壹元贰角叁角",
        "壹元垃圾",
        "壹元整伍分",
        "负壹元",
    ):
        with pytest.raises(ValueError):
            api.parse_amount(invalid)
    assert api.add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert api.term_dates("2024年2月29日", "2025-02-28", 12)["matches"] is True
    with pytest.raises(ValueError):
        api.term_dates("2024-02-29", "2023-01-01", 12)


def test_standalone_skills_without_repository_imports(tmp_path):
    import shutil

    for asset, script in (("cn-amount-date-check", "amount_date.py"), ("evidence-grounded-extraction", "grounding.py")):
        target = tmp_path / asset
        shutil.copytree(ASSETS / asset, target)
        result = subprocess.run(
            [sys.executable, "-I", str(target / "scripts" / script), "--self-test"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr


def test_grounded_rejection_and_explicit_unknown():
    api = module("evidence-grounded-extraction", "grounding")
    lines = {"D01:L1.1": {"doc_id": "D01", "page": 1, "text": "合同编号：HT-SYN-001"}}
    spec = {"contract_no": {"type": "text", "required": True}}
    assert api.check(spec, lines, {"key": "contract_no", "value": "HT-SYN-001", "refs": ["D01:L1.1"]})["ok"]
    for submission in (
        {"key": "unknown", "value": "HT-SYN-001", "refs": ["D01:L1.1"]},
        {"key": "contract_no", "value": "HT-SYN-002", "refs": ["D01:L1.1"]},
        {"key": "contract_no", "value": "HT-SYN-001", "refs": ["D02:L1.1"]},
        {"key": "contract_no", "value": "HT-SYN-001", "refs": []},
        {"key": "contract_no", "value": None, "refs": []},
    ):
        assert not api.check(spec, lines, submission)["ok"]
    assert api.check(spec, lines, {"key": "contract_no", "value": None, "refs": [], "note": "原文缺失"})["ok"]


async def test_sdk_rail_never_remembers_and_nonce_is_exact_once():
    from types import SimpleNamespace

    from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall
    from openjiuwen.harness.rails.interrupt.interrupt_base import ApproveResult, InterruptResult, RejectResult

    api = module("strict-confirm-rail", "strict_confirm")
    scope = api.Scope(session="session-a", case="case-a", role="reviewer")
    ledger = api.ConfirmationLedger()
    snapshot = ["version-1"]
    rail = api.StrictConfirmRail(ledger, scope, ["fake_transfer"], lambda: snapshot[0])
    call = ToolCall(id="call-1", type="function", name="fake_transfer", arguments='{"amount":"1.00"}')
    ctx = SimpleNamespace()
    assert isinstance(await rail.resolve_interrupt(ctx, call, None, {"fake_transfer": True}), InterruptResult)
    assert isinstance(await rail.resolve_interrupt(ctx, call, {"approved": "true"}), RejectResult)
    call = call.model_copy(update={"id": "call-2"})
    await rail.resolve_interrupt(ctx, call, None)
    snapshot[0] = "version-2"
    assert isinstance(await rail.resolve_interrupt(ctx, call, {"approved": True}), RejectResult)
    call = call.model_copy(update={"id": "call-3"})
    await rail.resolve_interrupt(ctx, call, None)
    assert isinstance(await rail.resolve_interrupt(ctx, call, {"approved": True}), ApproveResult)
    nonce = rail.take_nonce(call.id)
    assert nonce and rail.take_nonce(call.id) is None
    for wrong in (
        api.Scope("session-b", "case-a", "reviewer"),
        api.Scope("session-a", "case-b", "reviewer"),
        api.Scope("session-a", "case-a", "other"),
    ):
        assert not ledger.consume(nonce, wrong, "fake_transfer", {"amount": "1.00"}, "version-2")
    assert not ledger.consume(nonce, scope, "fake_transfer", {"amount": "2.00"}, "version-2")
    assert not ledger.consume(nonce, scope, "other", {"amount": "1.00"}, "version-2")
    assert ledger.consume(nonce, scope, "fake_transfer", {"amount": "1.00"}, "version-2")
    assert not ledger.consume(nonce, scope, "fake_transfer", {"amount": "1.00"}, "version-2")
    assert isinstance(await rail.resolve_interrupt(ctx, call, {"approved": True}), RejectResult)


def test_connector_declares_all_tools_without_secrets():
    from loanreview.schemas.tool_io import TOOL_INPUTS

    data = json.loads((ASSETS / "loan-review-mcp/tools.json").read_text())
    assert set(data) == set(TOOL_INPUTS) and len(data) == 25
    config = json.loads((ASSETS / "loan-review-mcp/mcp.json").read_text())
    assert config["command"] and "--role" in config["args"]
    assert config["env"]["LR_MCP_EXPLICIT_CONFIG"] == "1"
    assert config["env"]["LLM_ENABLED"] == "false"


def test_screenshot_outputs_are_ignored():
    for path in ("web/test-results/demo.png", "web/playwright-report/index.html"):
        assert subprocess.run(["git", "check-ignore", "--quiet", path], cwd=ROOT).returncode == 0
