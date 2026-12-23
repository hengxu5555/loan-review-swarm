import copy

from evals.graders import conditions, evidence, extraction, outcome


def test_outcome_missing_deferred_and_blocker_are_distinct():
    truth = {
        "expected_verdict": "reject",
        "expected_findings": [
            {"check_id": "A", "status": "fail"},
            {"check_id": "B", "status": "fail"},
            {"check_id": "C", "status": "pass", "human_ok": True},
        ],
    }
    state = {
        "findings": [
            {"check_id": "A", "status": "pass"},
            {"check_id": "B", "status": "needs_human"},
            {"check_id": "C", "status": "needs_human"},
        ],
        "report": None,
    }
    result = outcome.grade(state, truth, {"A": "blocker", "B": "major"})
    assert result["blocker_false_releases"]["value"] == 1
    assert result["check_recall"]["value"] == 0.5
    assert result["check_precision"]["value"] is None
    assert result["excess_needs_human"]["value"] == 1
    assert result["needs_human_rate"]["value"] == 2 / 3
    assert result["verdict_accuracy"]["value"] is None
    assert all(value["value"] is None for value in outcome.grade(None, truth, {}).values())


def test_subject_specific_truth_cannot_be_hidden_by_another_subject():
    truth = {
        "expected_verdict": "reject",
        "expected_findings": [{"check_id": "A", "subject_key": "bad", "status": "fail"}],
    }
    state = {
        "findings": [
            {"check_id": "A", "subject_key": "bad", "status": "pass"},
            {"check_id": "A", "subject_key": "other", "status": "fail"},
        ],
        "report": {"verdict": "approve"},
    }
    result = outcome.grade(state, truth, {"A": "blocker"})
    assert result["blocker_false_releases"]["value"] == 1 and result["check_recall"]["value"] == 0


def test_conditions_use_distinct_maximum_matching_and_check_mapping():
    truth = {
        "expected_conditions": [
            {"keywords": ["保证"], "category": "guarantee", "bound_check_id": "C-CON-002"},
            {"keywords": ["追加", "保证"], "category": "guarantee", "bound_check_id": "C-CON-002"},
        ]
    }
    state = {
        "conditions": [
            {"text": "追加保证人", "category": "guarantee", "bound_check_id": "C-CON-002"},
            {"text": "签署保证合同", "category": "documents", "bound_check_id": None},
        ]
    }
    scores = conditions.grade(state, truth)
    assert scores["condition_recall"]["value"] == 1
    assert scores["condition_mapping_accuracy"]["value"] == 0.5
    assert conditions.grade({"conditions": state["conditions"][:1]}, truth)["condition_recall"]["value"] == 0.5


def test_evidence_requires_correct_document_page_not_only_page_number():
    truth = {
        "expected_findings": [{"check_id": "A", "status": "fail", "page": 2, "file": "01.pdf", "doc_type": "invoice"}]
    }
    state = {
        "documents": [{"doc_id": "wrong", "file_name": "02.pdf", "doc_type": "invoice"}],
        "findings": [{"check_id": "A", "status": "needs_human", "evidence": [{"doc_id": "wrong", "page": 2}]}],
    }
    assert evidence.grade(state, truth)["evidence_page_hit_rate"]["value"] == 0
    state["documents"][0]["file_name"] = "01.pdf"
    assert evidence.grade(state, truth)["evidence_page_hit_rate"]["value"] == 1


def field_fixture():
    return {
        "facts": {
            "documents": [{"doc_id": "truth", "doc_type": "invoice"}],
            "invoices": [
                {"doc_id": "truth", "invoice_no": {"value": "000001"}, "total_with_tax": {"value": "1000.00"}}
            ],
        },
        "manifest": {
            "files": [
                {"doc_id": "truth", "file": "01.pdf", "doc_type": "invoice", "version": "unknown", "scanned_pages": [2]}
            ]
        },
        "render_log": {
            "01.pdf": {
                "invoice_no": [{"doc_id": "truth", "page": 1, "line_text": "号码000001"}],
                "total_with_tax": [{"doc_id": "truth", "page": 2, "line_text": "合计1000.00"}],
            }
        },
    }, {
        "documents": [{"doc_id": "runtime", "file_name": "01.pdf", "doc_type": "invoice", "version_label": "unknown"}],
        "fields": [
            {
                "doc_id": "runtime",
                "key": "invoice_no",
                "value": "000001",
                "evidence": {"page": 1, "text": "号码000001"},
            },
            {
                "doc_id": "runtime",
                "key": "total_with_tax",
                "value": "1000",
                "evidence": {"page": 2, "text": "合计1000.00"},
            },
        ],
        "field_submissions": [
            {"id": 1, "doc_id": "runtime", "key": "total_with_tax", "accepted": False},
            {"id": 2, "doc_id": "runtime", "key": "total_with_tax", "accepted": True},
        ],
    }


def test_extraction_matches_runtime_ids_and_scores_source_per_field():
    artifacts, state = field_fixture()
    scores = extraction.grade(state, artifacts)
    assert all(
        scores[key]["value"] == 1
        for key in (
            "classification_accuracy",
            "digital_field_accuracy",
            "scanned_field_accuracy",
            "reference_hit_rate",
            "rejection_correction_rate",
        )
    )
    state["field_submissions"].append({"id": 3, "doc_id": "runtime", "key": "total_with_tax", "accepted": False})
    assert extraction.grade(state, artifacts)["rejection_correction_rate"]["value"] == 0
    state["fields"][1]["evidence"]["page"] = 1
    assert extraction.grade(state, artifacts)["reference_hit_rate"]["value"] == 0.5


def test_missing_extraction_observation_is_not_perfect_or_zero_accuracy():
    artifacts, state = field_fixture()
    state = copy.deepcopy(state)
    state["fields"] = None
    assert all(value["value"] is None for value in extraction.grade(state, artifacts).values())
