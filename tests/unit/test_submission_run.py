"""Field history attribution is exact; legacy evidence is never assigned to a new run."""

import json
import sqlite3
from pathlib import Path

from sqlmodel import Session, select

from loanreview.config import Settings
from loanreview.docs.service import DocFieldService
from loanreview.fields.store import FieldSubmissionRow
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.db import transaction
from loanreview.store.models import RunRow
from loanreview.store.repository import Repository


def test_old_submission_schema_is_migrated_without_fabricating_run_ownership(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE field_submissions (id INTEGER PRIMARY KEY, case_id TEXT, doc_id TEXT, "
                           "key TEXT, actor TEXT, at TEXT, input_json TEXT, accepted BOOL, code TEXT, reason TEXT)")
        connection.execute("INSERT INTO field_submissions VALUES(1,'old','doc','amount','doc_clerk','synthetic',"
                           "'{}',1,'','')")
    settings = Settings(_env_file=None, db_url=f"sqlite:///{path}", var_dir=tmp_path / "state")
    for _ in range(2):
        repo = Repository(settings)
        with Session(repo.engine) as session:
            row = session.get(FieldSubmissionRow, 1)
            assert row.run_id is None and row.case_id == "old" and row.accepted
        repo.engine.dispose()


def test_field_history_binds_only_current_running_agent_run(tmp_path):
    repo = Repository(Settings(_env_file=None, db_url=f"sqlite:///{tmp_path}/state.db", var_dir=tmp_path / "state"))
    case_id = open_agent_case(repo, Path("data/dev/dev-001"))
    run = begin_agent_run(repo, case_id)
    service = DocFieldService(repo)
    with transaction(repo.engine) as session:
        service._audit(session, case_id, "doc", "amount", "doc_clerk", {"refs": ["D01:L1.2"]}, True, "", "")
        row = session.get(RunRow, run.run_id)
        row.status = "completed"
        session.add(row)
    with transaction(repo.engine) as session:
        service._audit(session, case_id, "doc", "amount", "doc_clerk", {}, False, "E_INVALID", "synthetic")
    with Session(repo.engine) as session:
        rows = session.exec(select(FieldSubmissionRow).order_by(FieldSubmissionRow.id)).all()
    assert rows[0].run_id == run.run_id and rows[1].run_id is None
    assert json.loads(rows[0].input_json)["refs"] == ["D01:L1.2"]
