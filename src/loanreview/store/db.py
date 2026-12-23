"""A single local SQLite database with atomic writes and immutable audit records."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine


def create_db(url: str) -> Engine:
    if not url.startswith("sqlite:///"):
        raise ValueError("This demo supports SQLite databases only")
    location = url.removeprefix("sqlite:///")
    if location != ":memory:":
        Path(location).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15})

    @event.listens_for(engine, "connect")
    def configure(dbapi_connection: object, connection_record: object) -> None:
        cursor = dbapi_connection.cursor()  # SQLite connection supplied by SQLAlchemy
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

    SQLModel.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(field_submissions)")}
        if columns and "run_id" not in columns:
            # Historical rows deliberately remain NULL: a case or timestamp
            # cannot prove which SDK run produced a submission.
            conn.exec_driver_sql("ALTER TABLE field_submissions ADD COLUMN run_id TEXT")
        for table in ("findings", "human_decisions", "tool_calls"):
            for action in ("UPDATE", "DELETE"):
                conn.exec_driver_sql(
                    f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{action.lower()} "
                    f"BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'append-only audit record'); END"
                )
    return engine


@contextmanager
def transaction(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
