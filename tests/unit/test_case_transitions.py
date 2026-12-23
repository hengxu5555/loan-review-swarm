import pytest

from loanreview.schemas import CaseStatus
from loanreview.store.case_repo import TRANSITIONS, InvalidTransition, transition


@pytest.mark.parametrize("source", list(CaseStatus))
@pytest.mark.parametrize("target", list(CaseStatus))
def test_every_state_pair(source: CaseStatus, target: CaseStatus):
    if target in TRANSITIONS[source]:
        assert transition(source.value, target) == target.value
    else:
        with pytest.raises(InvalidTransition):
            transition(source.value, target)
