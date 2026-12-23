from evals.graders.review_cycles import grade


def e(kind, **data):
    return {"kind": kind, "data": data}


def test_missing_votes_and_plain_timeout_are_unobserved():
    for events in ([], [e("run_finished", status="failed")], [e("task_created", task_id="a", max_review_rounds=2)]):
        assert grade(events)["review_loop_rate"]["value"] is None


def test_round_cap_requires_failure_and_counts_tasks_not_votes():
    events = [e("task_created", task_id=t, max_review_rounds=2) for t in ("a", "b")]
    events += [e("task_review_vote", task_id="a", review_round=2, decision="pass", reviewer="v"),
               e("task_review_vote", task_id="b", review_round=1, decision="fail", reviewer="v"),
               e("task_review_vote", task_id="b", review_round=2, decision="fail", reviewer="v"),
               e("task_review_vote", task_id="b", review_round=2, decision="fail", reviewer="v")]
    metrics = grade(events)
    assert metrics["review_loop_rate"]["value"] == .5
    assert metrics["review_loop_rate"]["denominator"] == 2
    assert metrics["review_rounds_total"]["value"] == 3
    assert metrics["review_rounds_max"]["value"] == 2


def test_unknown_cap_and_invalid_round_do_not_fabricate_zero():
    events = [e("task_review_vote", task_id="a", review_round=1, decision="pass"),
              e("task_review_vote", task_id="bad", review_round=True, decision="fail")]
    metrics = grade(events)
    assert metrics["review_loop_rate"]["value"] is None
    assert metrics["review_rounds_total"]["value"] == 1


def test_exceeded_cap_is_flagged_even_if_later_passed():
    events = [e("task_created", task_id="a", max_review_rounds=2),
              e("task_review_vote", task_id="a", review_round=3, decision="pass")]
    assert grade(events)["review_loop_rate"]["numerator"] == 1
