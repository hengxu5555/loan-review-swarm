from sqlmodel import Session, select

from loanreview.schemas import Finding
from loanreview.store.models import FindingRow


def current_findings(session: Session, case_id: str) -> list[Finding]:
    rows = session.exec(select(FindingRow).where(FindingRow.case_id == case_id)).all()
    superseded = {row.supersedes for row in rows if row.supersedes}
    heads = [Finding.model_validate_json(row.payload) for row in rows if row.finding_id not in superseded]
    return sorted(heads, key=lambda f: (f.check_id, f.subject_key, f.finding_id))


def append_finding(session: Session, finding: Finding, run_id: str) -> None:
    if finding.supersedes:
        previous = session.get(FindingRow, finding.supersedes)
        if previous is None or (previous.case_id, previous.check_id, previous.subject_key) != (
            finding.case_id,
            finding.check_id,
            finding.subject_key,
        ):
            raise ValueError("被替代的结论必须属于同一案件、检查项和对象")
        if session.exec(select(FindingRow).where(FindingRow.supersedes == finding.supersedes)).first():
            raise ValueError("结论已更新，请刷新后重试")
    session.add(
        FindingRow(
            finding_id=finding.finding_id,
            case_id=finding.case_id,
            check_id=finding.check_id,
            subject_key=finding.subject_key,
            run_id=run_id,
            supersedes=finding.supersedes,
            payload=finding.model_dump_json(),
        )
    )
    session.flush()
