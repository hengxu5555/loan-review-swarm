from loanreview.schemas import CaseStatus


class InvalidTransition(ValueError):
    pass


TRANSITIONS: dict[CaseStatus, set[CaseStatus]] = {
    CaseStatus.RECEIVED: {CaseStatus.INGESTED, CaseStatus.FAILED},
    CaseStatus.INGESTED: {CaseStatus.EXTRACTED, CaseStatus.FAILED},
    CaseStatus.EXTRACTED: {CaseStatus.REVIEWING},
    CaseStatus.REVIEWING: {CaseStatus.AWAITING_HUMAN, CaseStatus.DRAFTED, CaseStatus.FAILED},
    CaseStatus.AWAITING_HUMAN: {CaseStatus.REVIEWING},
    CaseStatus.DRAFTED: {CaseStatus.DECIDED, CaseStatus.REVIEWING},
    CaseStatus.FAILED: {CaseStatus.REVIEWING},
    CaseStatus.DECIDED: set(),
}


def transition(current: str, target: CaseStatus) -> str:
    if target not in TRANSITIONS[CaseStatus(current)]:
        raise InvalidTransition(f"非法状态迁移：{current} → {target.value}")
    return target.value
