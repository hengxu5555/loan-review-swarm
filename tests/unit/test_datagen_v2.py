import copy
from random import Random

import pytest

from datagen import names
from datagen.build import prepared_case, scenarios
from datagen.defects import DEFECTS, apply
from datagen.generate import CHECKS
from datagen.templates import TEMPLATES, make_documents
from datagen.traps import TRAPS


def test_fictional_names_and_identifiers_1000():
    rnd = Random(20261103)
    for _ in range(1000):
        company = names.company(rnd)
        assert company.startswith("模拟") and not any(word in company for word in names.BLACKLIST)
        code = names.invalid_uscc(rnd)
        assert len(code) == 18 and code[-1] != names.checksum(code[:-1])
        account = names.account(rnd)
        invoice = names.invoice(rnd)
        assert len(account) == 19 and account.isdigit() and account.startswith("000000")
        assert len(invoice) == 20 and invoice.isdigit() and invoice.startswith("00000")


@pytest.mark.parametrize("template", TEMPLATES)
def test_template_business_values_are_consistent(template):
    docs = make_documents("synthetic-template", template, Random(100))
    approval = next(d["fields"] for d in docs if d["doc_type"] == "credit_approval")
    loan = next(d["fields"] for d in docs if d["doc_type"] == "loan_contract")
    drawdown = next(d["fields"] for d in docs if d["doc_type"] == "drawdown_application")
    payment = next(d["fields"] for d in docs if d["doc_type"] == "entrusted_payment_application")
    invoice = next(d["fields"] for d in docs if d["doc_type"] == "invoice")
    assert int(float(drawdown["amount"])) <= int(float(loan["amount"])) <= int(float(approval["credit_limit"]))
    assert payment["amount"] == invoice["total_with_tax"] == drawdown["amount"]
    assert payment["payee_name"] == invoice["seller_name"]
    assert loan["borrower_name"] == drawdown["borrower_name"] == approval["borrower_name"]
    assert approval["approved_date"] <= loan["signed_date"] <= drawdown["application_date"] <= drawdown["planned_date"]
    for doc in docs:
        for key, value in doc["fields"].items():
            if "bank" in key or key == "lender_name":
                assert value == "示例银行"


@pytest.mark.parametrize("defect", sorted(DEFECTS))
def test_defects_only_mutate_declared_document_types(defect):
    before = make_documents("synthetic-defect", "liquidity_entrusted_guarantee", Random(100))
    after = copy.deepcopy(before)
    registry = apply(after, [defect])
    old = {d["file_name"]: d for d in before}
    new = {d["file_name"]: d for d in after}
    changed = {old[key]["doc_type"] for key in old if old[key] != new.get(key)}
    if registry:
        changed.add("invoice_registry")
    assert changed and changed <= set(DEFECTS[defect]["mutates"])


def test_dev_declarations_cover_20_checks_and_six_real_traps():
    cases = scenarios("dev")["cases"]
    assert len(cases) == 20 and len(scenarios("evolution")["cases"]) == 6
    defects = {name for case in cases for name in case["defects"]}
    assert {check for name in defects for check in DEFECTS[name]["triggers"]} == set(CHECKS)
    assert {name for case in cases for name in case["traps"]} == set(TRAPS)
    assert sum(not case["defects"] for case in cases) == 4
    for case in cases[:4]:
        docs, _ = prepared_case(case, 100)
        signed = next(d for d in docs if d["doc_type"] == "loan_contract" and d["version_label"] == "signed")
        if "misfiled_doc" in case["traps"]:
            assert not any(d["doc_type"] == "board_resolution" for d in docs)
            assert signed["appended_documents"][0]["page_count"] == 2
        if "scan_typo" in case["traps"]:
            assert signed["noise_heavy"] and signed["force_scan"]
        if "long_contract" in case["traps"]:
            assert signed["page_count"] == 12


def test_generator_rejects_sealed_split(tmp_path):
    from datagen.build import build

    with pytest.raises(ValueError, match="held-out"):
        build(tmp_path, ("test",))
    assert not any(tmp_path.iterdir())
