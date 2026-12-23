"""Answers derived solely from authored defects/traps and scenario declarations."""

from loanreview.schemas.evaluation import ExpectedCondition, ExpectedFindingV2, GroundTruthV2, OfficerAnswer
from loanreview.schemas.report import Verdict

from .defects import DEFECTS
from .generate import CHECKS, NON_REMEDIABLE

HUMAN_OK = {"C-APR-002", "C-CON-005", "C-USE-001", "C-USE-002", "C-USE-005"}


def make_ground_truth(case: dict, split: str, documents: list[dict], render_log: dict) -> GroundTruthV2:
    defects = case["defects"]
    failed = {check for defect in defects for check in DEFECTS[defect]["triggers"]}
    # These checks enumerate invoice objects; an absent invoice is reported by
    # completeness/payment coverage, never fabricated as a successful invoice.
    not_applicable = {"C-USE-002", "C-USE-006", "C-DATE-001"} if "doc_missing:invoice" in defects else set()
    if "condition_unmet" in defects:
        not_applicable.add("C-DOC-002")  # This scenario declares a guarantee obligation, no document-type condition.
    expected = []
    for check in CHECKS:
        target = next(
            (
                (kind, field)
                for defect in defects
                for target, kind, field in DEFECTS[defect]["locations"]
                if target == check
            ),
            (None, None),
        )
        kind, key = target
        location = next(
            (
                (file, entry)
                for file, fields in render_log.items()
                for field, entries in fields.items()
                for entry in entries
                if field == key and entry["doc_type"] == kind
            ),
            None,
        )
        expected.append(
            ExpectedFindingV2(
                check_id=check,
                status="fail" if check in failed else "not_applicable" if check in not_applicable else "pass",
                doc_type=kind,
                field_key=key,
                file=location[0] if location else None,
                page=location[1]["page"] if location else None,
                human_ok=check in HUMAN_OK,
            )
        )
    approval = next(doc for doc in documents if doc["doc_type"] == "credit_approval")
    conditions = []
    for key, text in approval["fields"].items():
        if key.startswith("conditions_text."):
            resolution = "决议" in text
            conditions.append(
                ExpectedCondition(
                    keywords=["决议"] if resolution else ["追加", "保证"],
                    category="documents" if resolution else "guarantee",
                    bound_check_id="C-DOC-002" if resolution else None,
                )
            )
    missing = []
    if "doc_missing:invoice" in defects:
        missing.append("invoice")
    if "extra_doc_missing" in defects:
        missing.append("board_resolution")
    if "condition_unmet" in defects:
        missing.append("guarantee_contract")
    verdict = Verdict.REJECT if failed & NON_REMEDIABLE else Verdict.APPROVE_AFTER_DOCS if failed else Verdict.APPROVE
    answers = []
    if "human_action" in case.get("evolution", {}):
        answers.append(OfficerAnswer(**case["evolution"]["human_action"], all_subjects=True))
    return GroundTruthV2(
        case_id=case["id"],
        split=split,
        scenario=case["template"],
        review_date="2026-09-10",
        injected_defects=defects,
        traps=case.get("traps", []),
        expected_findings=expected,
        expected_conditions=conditions,
        expected_missing_docs=missing,
        expected_verdict=verdict,
        officer_answers=answers,
        expected_after_policies={"synthetic-steel-policy": verdict} if split == "evolution" else {},
    )
