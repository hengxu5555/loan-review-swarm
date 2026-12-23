"""Records for the six-role agent protocol, separate from the legacy workbench."""

from sqlmodel import Field, SQLModel


class AgentCaseRow(SQLModel, table=True):
    __tablename__ = "agent_cases"
    case_id: str = Field(primary_key=True)
    fingerprint: str = Field(unique=True)
    run_id: str | None = None


class AgentGrantRow(SQLModel, table=True):
    __tablename__ = "agent_grants"
    token_hash: str = Field(primary_key=True)
    run_id: str = Field(index=True)
    case_id: str
    actor: str
    expires_at: float
    revoked: bool = False


class ToolConfirmationRow(SQLModel, table=True):
    __tablename__ = "tool_confirmations"
    token_hash: str = Field(primary_key=True)
    run_id: str
    case_id: str
    actor: str
    tool: str
    args_sha: str
    resource_sha: str = ""
    interaction_id: str = Field(unique=True)
    reviewer: str
    expires_at: float
    consumed: bool = False


class AgentAuditRow(SQLModel, table=True):
    __tablename__ = "agent_tool_calls"
    id: int | None = Field(default=None, primary_key=True)
    case_id: str
    run_id: str
    actor: str
    tool: str
    args_sha: str
    ok: bool
    code: str | None
    ms: float
    at: str


class ExtractionTodoRow(SQLModel, table=True):
    __tablename__ = "extraction_todos"
    id: str = Field(primary_key=True)
    case_id: str = Field(index=True)
    finding_id: str
    requested_by: str
    note: str
    resolved: bool = False


class AgentCheckStampRow(SQLModel, table=True):
    __tablename__ = "agent_check_stamps"
    case_id: str = Field(primary_key=True)
    check_id: str = Field(primary_key=True)
    facts_hash: str
