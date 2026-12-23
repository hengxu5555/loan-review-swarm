from evals.graders.initial_manual import capture
from loanreview import semantic  # noqa: F401 -- registry


def test_initial_counts_require_actual_predcison_draft():
    assert capture({"pending": []}) is None
    state = {"report": {"status": "draft"}, "decisions": [], "pending": [
        {"check_id": "C-USE-002"}, {"check_id": "C-CON-001"}]}
    assert capture(state) == {"all": 2, "semantic": 1, "source": "first_officer_observed_draft"}
    state["decisions"] = [{"id": "actual-decision"}]
    assert capture(state) is None
