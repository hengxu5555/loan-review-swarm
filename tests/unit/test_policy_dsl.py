"""Policy safety: guarded activation, correlated paths and finding-scoped overlays."""

from datetime import date
from decimal import Decimal

import pytest

from loanreview.policy.apply import apply_policies
from loanreview.policy.evaluator import evaluate, validate_regex
from loanreview.policy.paths import allowed_paths
from loanreview.policy.proposer import propose_from_decision
from loanreview.policy.store import validate_activation
from loanreview.rules.payment import C_USE_004
from loanreview.schemas import (
    CaseFacts,
    Evidence,
    FindingStatus,
    HumanDecision,
    InvoiceFacts,
    InvoiceItem,
    LoanContractFacts,
    Policy,
    PolicyWhen,
    Predicate,
    TradeContractFacts,
)
from loanreview.semantic import run_semantic
from loanreview.semantic.judges import C_USE_002


def f(value: str, doc: str) -> dict[str, object]:
    return {"value": value, "evidence": Evidence(doc_id=doc, page=1, text=value)}


def ctx() -> CaseFacts:
    return CaseFacts(
        case_id="synthetic",
        review_date=date(2026, 1, 1),
        documents=[],
        loan_contracts=[LoanContractFacts(doc_id="loan", version_label="signed", purpose=f("原材料采购", "loan"))],
        trade_contracts=[
            TradeContractFacts(doc_id="trade", contract_no=f("TC-1", "trade"), subject=f("钢材", "trade"))
        ],
        invoices=[
            InvoiceFacts(
                doc_id="invoice",
                trade_contract_no=f("TC-1", "invoice"),
                total_with_tax={"value": Decimal("100.25")},
                invoice_date={"value": date(2026, 1, 1)},
                items=[InvoiceItem(name=f("热轧卷板", "invoice")), InvoiceItem(name=f("设备", "invoice"))],
            )
        ],
    )


def policy(effect: FindingStatus = FindingStatus.PASS, policy_id: str = "P-0001") -> Policy:
    return Policy(
        policy_id=policy_id,
        check_id="C-USE-002",
        title="模拟钢材口径",
        when=PolicyWhen(
            all=[
                Predicate(path="invoices[*].items[*].name.value", op="eq", value="热轧卷板"),
                Predicate(path="trade_contracts[*].subject.value", op="eq", value="钢材"),
                Predicate(path="loan_contracts[*].purpose.value", op="eq", value="原材料采购"),
            ]
        ),
        effect=effect,
        rationale="人工批准的示例钢材采购审核口径",
        source_decision_ids=["decision"],
        created_by="模拟审核员",
        approved_by="模拟审核员",
        status="ACTIVE",
    )


def test_paths_come_from_schema() -> None:
    assert "invoices[*].items[*].name.value" in allowed_paths()
    assert "loan_contracts[*].purpose.value" in allowed_paths()
    assert "__class__" not in allowed_paths()


@pytest.mark.parametrize(
    "op,value,expected",
    [
        ("eq", "100.25", True),
        ("ne", "100.25", False),
        ("in", ["100.25"], True),
        ("not_in", ["3"], True),
        ("lte", "100.26", True),
        ("gte", "100.25", True),
        ("between", ["100", "101"], True),
        ("between", ["100"], False),
        ("gte", "nonsense", False),
        ("in", "100.25", False),
    ],
)
def test_typed_decimal_comparisons(op: str, value: object, expected: bool) -> None:
    when = PolicyWhen.model_validate({"all": [{"path": "invoices[*].total_with_tax.value", "op": op, "value": value}]})
    assert evaluate(when, ctx()) == expected


def test_dates_nfkc_and_missing_paths() -> None:
    facts = ctx()
    assert evaluate(
        PolicyWhen(all=[Predicate(path="invoices[*].invoice_date.value", op="gte", value="2026-01-01")]), facts
    )
    facts.invoices[0].items[0].name.value = "ＡＢＣ"
    assert evaluate(
        PolicyWhen(all=[Predicate(path="invoices[*].items[*].name.value", op="contains", value="ABC")]), facts
    )
    assert not evaluate(PolicyWhen(all=[Predicate(path="not_a_fact", op="not_exists")]), facts)
    assert not evaluate(PolicyWhen(all=[Predicate(path="approval.purpose.value", op="exists")]), facts)
    assert evaluate(PolicyWhen(all=[Predicate(path="approval.purpose.value", op="not_exists")]), facts)


def test_wildcards_correlate_same_invoice_and_item() -> None:
    facts = ctx()
    when = PolicyWhen(
        all=[
            Predicate(path="invoices[*].items[*].name.value", op="eq", value="热轧卷板"),
            Predicate(path="invoices[*].items[*].name.value", op="eq", value="设备"),
        ]
    )
    assert not evaluate(when, facts)
    when = PolicyWhen(
        all=[Predicate(path="invoices[*].items[*].name.value", op="eq", value="热轧卷板")],
        any=[Predicate(path="invoices[*].items[*].name.value", op="contains", value="卷板")],
    )
    assert evaluate(when, facts)


@pytest.mark.parametrize("pattern", ["(a+)+", "a+a+", "a|b", "a" * 101, "[", r"a\1"])
def test_unsafe_regex_rejected(pattern: str) -> None:
    with pytest.raises(ValueError):
        validate_regex(pattern)


def test_safe_regex_uses_fullmatch() -> None:
    facts = ctx()
    path = "trade_contracts[*].subject.value"
    assert evaluate(PolicyWhen(all=[Predicate(path=path, op="regex", value="钢材")]), facts)
    assert not evaluate(PolicyWhen(all=[Predicate(path=path, op="regex", value="钢")]), facts)


def test_blocker_cannot_activate_relaxing_policy() -> None:
    p = policy().model_copy(update={"check_id": "C-USE-004"})
    with pytest.raises(ValueError, match="cannot be relaxed"):
        validate_activation(p, C_USE_004)


def test_overly_broad_or_disjunctive_policy_cannot_activate() -> None:
    p = policy()
    p.when = PolicyWhen(all=p.when.all[:2])
    with pytest.raises(ValueError, match="omits"):
        validate_activation(p, C_USE_002)
    p.when = PolicyWhen(any=policy().when.all)
    with pytest.raises(ValueError, match="both sides"):
        validate_activation(p, C_USE_002)


def test_policy_only_overrides_the_target_item_and_preserves_original() -> None:
    facts = ctx()
    findings = run_semantic(facts, ["C-USE-002"])
    assert all(f.status == FindingStatus.NEEDS_HUMAN for f in findings)
    first = apply_policies(findings[0], facts, [policy()], C_USE_002)
    other = apply_policies(findings[1], facts, [policy()], C_USE_002)
    assert len(first) == 2 and first[1].status == FindingStatus.PASS
    assert first[1].supersedes == first[0].finding_id
    assert first[1].policy_refs == ["P-0001@1"]
    assert len(other) == 1
    assert first[0].status == FindingStatus.NEEDS_HUMAN


def test_conflict_escalates_and_wrong_trade_trap_never_passes() -> None:
    facts = ctx()
    finding = run_semantic(facts, ["C-USE-002"])[0]
    output = apply_policies(finding, facts, [policy(), policy(FindingStatus.FAIL, "P-0002")], C_USE_002)
    assert output[-1].status == FindingStatus.NEEDS_HUMAN
    facts.trade_contracts[0].subject.value = "生产设备"
    assert len(apply_policies(finding, facts, [policy()], C_USE_002)) == 1


def test_proposer_keeps_three_sides_and_only_creates_draft() -> None:
    facts = ctx()
    finding = run_semantic(facts, ["C-USE-002"])[0]
    decision = HumanDecision(
        case_id=facts.case_id,
        finding_id=finding.finding_id,
        reviewer="模拟审核员",
        action="OVERRIDE_PASS",
        comment="已核对为钢材原料采购。",
        promote_to_policy=True,
    )
    draft = propose_from_decision(decision, finding, facts, "P-0001")
    assert draft is not None and draft.status == "PROPOSED"
    assert len(draft.when.all) == 3
    decision.promote_to_policy = False
    assert propose_from_decision(decision, finding, facts, "P-0001") is None
    decision.promote_to_policy = True
    decision.action = "CONFIRM"
    assert propose_from_decision(decision, finding, facts, "P-0001") is None


def test_uncertain_extraction_cannot_be_relaxed_by_policy() -> None:
    facts = ctx()
    finding = run_semantic(facts, ["C-USE-002"])[0]
    # Semantic uncertainty is what an approved policy resolves, if the source facts are reliable.
    assert finding.confidence == 0
    assert apply_policies(finding, facts, [policy()], C_USE_002)[-1].status == FindingStatus.PASS
    facts.invoices[0].items[0].name.confidence = 0.5
    assert len(apply_policies(finding, facts, [policy()], C_USE_002)) == 1
    facts.invoices[0].items[0].name.confidence = 1
    facts.loan_contracts[0].purpose.evidence = None
    assert len(apply_policies(finding, facts, [policy()], C_USE_002)) == 1


def test_semantic_policy_cannot_constrain_metadata_instead_of_values() -> None:
    proposed = policy()
    proposed.when = PolicyWhen(
        all=[
            Predicate(path="invoices[*].items[*].name.confidence", op="eq", value=1),
            Predicate(path="trade_contracts[*].subject.value", op="eq", value="钢材"),
            Predicate(path="loan_contracts[*].purpose.value", op="eq", value="原材料采购"),
        ]
    )
    with pytest.raises(ValueError, match="compared fact"):
        validate_activation(proposed, C_USE_002)


def test_noneligible_warning_can_only_tighten_a_pass() -> None:
    facts = ctx()
    original = run_semantic(facts, ["C-USE-002"])[0]
    warning = policy(FindingStatus.WARN).model_copy(update={"check_id": "C-USE-004"})
    validate_activation(warning, C_USE_004)
    passed = original.model_copy(update={"check_id": "C-USE-004", "status": FindingStatus.PASS})
    assert apply_policies(passed, facts, [warning], C_USE_004)[-1].status == FindingStatus.WARN
    failed = passed.model_copy(update={"status": FindingStatus.FAIL})
    assert len(apply_policies(failed, facts, [warning], C_USE_004)) == 1
    pending = passed.model_copy(update={"status": FindingStatus.NEEDS_HUMAN})
    assert len(apply_policies(pending, facts, [warning], C_USE_004)) == 1


def test_condition_scope_does_not_mix_independent_approval_conditions() -> None:
    from loanreview.policy.apply import scoped_facts
    from loanreview.schemas import ApprovalCondition

    facts = ctx()
    facts.approval_conditions = [
        ApprovalCondition(
            cond_id="condition-one",
            text="提供股东会决议",
            category="documents",
            evidence=Evidence(doc_id="approval", page=1, text="提供股东会决议"),
            parse_confidence=1,
        ),
        ApprovalCondition(
            cond_id="condition-two",
            text="新增担保条件",
            category="guarantee",
            evidence=Evidence(doc_id="approval", page=1, text="新增担保条件"),
            parse_confidence=1,
        ),
    ]
    finding = run_semantic(facts, ["C-APR-002"])[0]
    scoped = scoped_facts(finding, facts)
    assert [condition.cond_id for condition in scoped.approval_conditions] == ["condition-one"]
