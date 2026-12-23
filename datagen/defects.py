"""Independent declarations, not outputs learned from the review engine."""

from .generate import DEFECTS as DECLARATIONS
from .generate import inject

DEFECTS = {
    name: {
        "triggers": {check: "fail" for check, _, _ in targets},
        "locations": targets,
        "mutates": (
            ["drawdown_application", "entrusted_payment_application"]
            if name == "over_limit"
            else ["invoice_registry"]
            if name == "invoice_reused"
            else ["loan_contract"]
            if name
            in {
                "contract_amount_mismatch",
                "rate_out_of_range",
                "term_too_long",
                "borrower_name_variant",
                "contract_clause_tampered",
                "seal_missing",
            }
            else [targets[0][1]]
        ),
    }
    for name, targets in DECLARATIONS.items()
}


def apply(documents: list[dict], defects: list[str]) -> list[dict]:
    if set(defects) - DEFECTS.keys():
        raise ValueError("unknown defect declaration")
    return inject(documents, defects)
