"""Business templates; new v2 files never alter legacy fixture values."""

from random import Random

from . import names
from .generate import base_documents

TEMPLATES = ("liquidity_entrusted_guarantee", "liquidity_entrusted_mortgage", "liquidity_self_guarantee")


def make_documents(case_id: str, template: str, rnd: Random) -> list[dict]:
    if template not in TEMPLATES:
        raise ValueError("unknown synthetic template")
    docs = base_documents(case_id, rnd.randrange(10000, 99999))
    old = docs[0]["fields"]
    replacements = {
        old["borrower_name"]: names.company(rnd),
        old["borrower_uscc"]: names.invalid_uscc(rnd),
        old["guarantor_names"]: names.company(rnd, industry="实业"),
    }
    payment = next(d["fields"] for d in docs if d["doc_type"] == "entrusted_payment_application")
    license_fields = next(d["fields"] for d in docs if d["doc_type"] == "payee_license")
    replacements.update(
        {
            payment["payee_name"]: names.company(rnd, industry="钢材"),
            payment["payee_account"]: names.account(rnd),
            license_fields["uscc"]: names.invalid_uscc(rnd),
        }
    )
    for doc in docs:
        for key, value in doc["fields"].items():
            if isinstance(value, str):
                doc["fields"][key] = (
                    names.BANK if "bank" in key or key == "lender_name" else replacements.get(value, value)
                )
        if doc["doc_type"] == "invoice":
            doc["fields"]["invoice_no"] = names.invoice(rnd)
        if template.endswith("mortgage"):
            if doc["doc_type"] == "guarantee_contract":
                doc["doc_type"] = "mortgage_contract"
                doc["fields"]["guarantee_type"] = "抵押"
            if doc["doc_type"] == "credit_approval":
                doc["fields"]["guarantee_types"] = "抵押"
        if template == "liquidity_self_guarantee":
            if doc["doc_type"] == "drawdown_application":
                doc["fields"]["payment_method"] = "自主支付"
            for key in ("amount", "total_with_tax", "items.0.amount_with_tax"):
                if doc["fields"].get(key) == "600000.00":
                    doc["fields"][key] = "400000.00"
    return docs
