from sqlmodel import Field, SQLModel


class FieldValueRow(SQLModel, table=True):
    __tablename__ = "agent_field_values"
    case_id: str = Field(primary_key=True)
    doc_id: str = Field(primary_key=True)
    key: str = Field(primary_key=True)
    payload: str


class FieldSubmissionRow(SQLModel, table=True):
    __tablename__ = "field_submissions"
    id: int | None = Field(default=None, primary_key=True)
    case_id: str = Field(index=True)
    run_id: str | None = None
    doc_id: str
    key: str
    actor: str
    at: str
    input_json: str
    accepted: bool
    code: str
    reason: str


class ClassificationRow(SQLModel, table=True):
    __tablename__ = "agent_doc_classifications"
    id: int | None = Field(default=None, primary_key=True)
    case_id: str = Field(index=True)
    doc_id: str
    actor: str
    at: str
    payload: str
