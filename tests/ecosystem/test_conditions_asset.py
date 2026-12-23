import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def helper():
    path = ROOT / "ecosystem/assets/credit-approval-conditions/scripts/conditions.py"
    spec = importlib.util.spec_from_file_location("condition_asset", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cross_page_continuation_and_composite_requirement_stay_together():
    api = helper()
    lines = [
        {"ref": "D01:L1.1", "text": "放款条件：", "page": 1},
        {"ref": "D01:L1.2", "text": "1. 放款前须提供决议并办妥抵押登记，", "page": 1},
        {"ref": "D01:L2.1", "text": "且由经办人员复核后方可提款。", "page": 2},
        {"ref": "D01:L2.2", "text": "2. 贷款仅用于采购原材料，不得转入关联方账户。", "page": 2},
        {"ref": "D01:L2.3", "text": "批复日期：2026年12月1日", "page": 2},
    ]
    values = api.candidates(lines)
    assert len(values) == 2
    assert values[0]["refs"] == ["D01:L1.2", "D01:L2.1"]
    assert "提供决议并办妥抵押登记" in values[0]["text"]
    assert values[0]["requires_review"] is True
    assert "bound_check_id" not in values[0]
    assert api.validate_coverage(values, lines)["covered"]


def test_unnumbered_conditions_never_imply_no_conditions():
    api = helper()
    lines = [
        {"ref": "D01:L1.1", "page": 1, "text": "放款前应落实股东会决议。"},
        {"ref": "D01:L1.2", "page": 1, "text": "提款须采用受托支付。"},
    ]
    values = api.candidates(lines)
    assert len(values) == 2
    assert not api.validate_coverage(values[:1], lines)["covered"]
    assert api.validate_coverage([], []) == {"covered": False, "reason": "empty_requires_full_review"}


def test_cannot_rewrite_condition_or_import_a_foreign_reference():
    api = helper()
    lines = [{"ref": "D01:L1.1", "page": 1, "text": "放款前须完成抵押登记。"}]
    original = api.candidates(lines)
    assert not api.validate_coverage([{**original[0], "text": "已通过"}], lines)["covered"]
    assert not api.validate_coverage([{**original[0], "refs": ["D02:L1.1"]}], lines)["covered"]


def test_synthetic_footer_is_not_a_condition_continuation_and_ocr_confidence_is_preserved():
    api = helper()
    lines = [
        {"ref": "D01:L1.21", "text": "放款前提供股东会决议", "confidence": 0.55},
        {"ref": "D01:L1.22", "text": "示例银行 / 所有主体和号码均为虚构 | 1 / 1"},
    ]
    values = api.candidates(lines)
    assert values[0]["refs"] == ["D01:L1.21"] and values[0]["confidence"] == 0.55


def test_section_boundary_and_other_document_cannot_continue_prior_condition():
    api = helper()
    lines = [
        {"ref": "D01:L1.1", "text": "放款条件：提供股东会决议"},
        {"ref": "D01:L1.2", "text": "批复日期：2026年12月9日"},
        {"ref": "D01:L1.3", "text": "审批机构：虚构银行"},
        {"ref": "D02:L1.1", "text": "提供抵押登记证明"},
    ]
    values = api.candidates(lines)
    assert len(values) == 2
    assert values[0]["refs"] == ["D01:L1.1"]
    assert values[1]["refs"] == ["D02:L1.1"]
