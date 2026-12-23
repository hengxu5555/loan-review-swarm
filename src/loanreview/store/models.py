"""SQLite records; Pydantic JSON snapshots preserve domain types and evidence."""

from sqlmodel import Field, SQLModel


class CaseRow(SQLModel, table=True):
    __tablename__ = "cases"
    case_id: str = Field(primary_key=True)
    status: str
    review_date: str
    created_at: str
    orchestration: str = "pipeline"
    facts_json: str
    report_json: str | None = None
    source_dir: str


class DocumentRow(SQLModel, table=True):
    __tablename__ = "documents"
    doc_id: str = Field(primary_key=True)
    case_id: str = Field(index=True)
    payload: str
    path: str
    blocks_json: str = "[]"
    fields_json: str = "[]"


class FindingRow(SQLModel, table=True):
    __tablename__ = "findings"
    finding_id: str = Field(primary_key=True)
    case_id: str = Field(index=True)
    check_id: str = Field(index=True)
    subject_key: str
    run_id: str
    supersedes: str | None = Field(default=None, unique=True)
    payload: str


class DecisionRow(SQLModel, table=True):
    __tablename__ = "human_decisions"
    decision_id: str = Field(primary_key=True)
    case_id: str = Field(index=True)
    finding_id: str = Field(unique=True)
    payload: str


class PolicyRow(SQLModel, table=True):
    __tablename__ = "policies"
    policy_id: str = Field(primary_key=True)
    version: int = Field(primary_key=True)
    status: str
    payload: str


class PolicyHitRow(SQLModel, table=True):
    __tablename__ = "policy_hits"
    finding_id: str = Field(primary_key=True)
    policy_id: str = Field(primary_key=True)
    version: int
    case_id: str = Field(index=True)


class InvoiceRow(SQLModel, table=True):
    __tablename__ = "invoice_registry"
    invoice_no: str = Field(primary_key=True)
    case_id: str
    amount: str


class RunRow(SQLModel, table=True):
    __tablename__ = "runs"
    run_id: str = Field(primary_key=True)
    case_id: str = Field(index=True)
    requested_mode: str
    mode: str
    status: str
    started_at: str
    ended_at: str | None = None
    error: str | None = None
    facts_hash: str
    policy_snapshot: str
    tokens_in: int = 0
    tokens_out: int = 0


class EventRow(SQLModel, table=True):
    __tablename__ = "events"
    id: int | None = Field(default=None, primary_key=True)
    case_id: str = Field(index=True)
    run_id: str
    payload: str


class CacheRow(SQLModel, table=True):
    __tablename__ = "review_cache"
    key: str = Field(primary_key=True)
    findings_json: str


class ToolCallRow(SQLModel, table=True):
    __tablename__ = "tool_calls"
    id: int | None = Field(default=None, primary_key=True)
    case_id: str
    actor: str
    tool: str
    at: str
    success: bool
    detail: str


class HumanQueueRow(SQLModel, table=True):
    __tablename__ = "human_queue"
    id: str = Field(primary_key=True)
    case_id: str = Field(index=True)
    check_id: str
    subject_key: str
    reason: str
    resolved_by: str | None = None


class SwarmGrantRow(SQLModel, table=True):
    __tablename__ = "swarm_grants"
    token_hash: str = Field(primary_key=True)
    run_id: str = Field(index=True)
    case_id: str
    actor: str
    expires_at: float
    revoked: bool = False


class SkillExperienceRow(SQLModel, table=True):
    __tablename__ = "skill_experiences"
    id: str = Field(primary_key=True)
    version: int = Field(primary_key=True)
    skill_id: str = Field(index=True)
    status: str
    payload: str


class SkillExperienceSnapshotRow(SQLModel, table=True):
    __tablename__ = "skill_experience_snapshots"
    run_id: str = Field(primary_key=True)
    payload: str
