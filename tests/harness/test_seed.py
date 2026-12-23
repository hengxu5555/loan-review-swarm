import copy
import json
from pathlib import Path

import pytest
from sqlmodel import Session, select

from datagen.build import build
from loanreview.config import Settings
from loanreview.docs.service import DocFieldService
from loanreview.fields.store import ClassificationRow, FieldSubmissionRow, FieldValueRow
from loanreview.harness.seed import seed_case
from loanreview.mcp_server.agent_service import AgentReviewService, ConditionReceiptRow
from loanreview.schemas import Finding, FindingStatus, Producer, Severity
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.db import transaction
from loanreview.store.models import CaseRow, FindingRow, RunRow
from loanreview.store.repository import Repository


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("seed-source")
    build(root, splits=("dev",), only=("dev-001", "dev-003", "dev-018"))
    return root


def fresh(tmp_path: Path, corpus: Path, case="dev-003"):
    source = corpus / "dev" / case
    repo = Repository(
        Settings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/db.sqlite",
            var_dir=tmp_path / "var",
            lr_allowed_roots=str(corpus),
            llm_enabled=False,
        )
    )
    cid = open_agent_case(repo, source)
    run = begin_agent_run(repo, cid)
    seed = {
        "synthetic": True,
        "truth_mode": True,
        "stage": "after_docs",
        "source_case_id": case,
        "facts": json.loads((source / "facts_truth.json").read_text()),
    }
    return repo, cid, run, seed


@pytest.mark.parametrize("stage", ["after_docs", "after_conditions", "after_review"])
def test_real_v2_stages_have_ledger_and_only_real_local_check_results(tmp_path, corpus, stage):
    repo, cid, run, seed = fresh(tmp_path, corpus)
    seed["stage"] = stage
    seed_case(repo, cid, seed)
    docs = DocFieldService(repo)
    assert docs.missing_required(cid) == {}
    facts = AgentReviewService(repo)._sync(cid)
    assert facts.case_id == cid and facts.drawdown.amount.value == 600000
    assert all(document.doc_id.startswith(cid + ":") for document in facts.documents)
    with Session(repo.engine) as session:
        submissions = session.exec(select(FieldSubmissionRow)).all()
        assert len(submissions) > 100 and {row.code for row in submissions} == {"SYNTHETIC_SEED"}
        assert all(json.loads(row.input_json)["code"] == "SYNTHETIC_SEED" for row in submissions)
        assert all(
            json.loads(row.payload)["code"] == "SYNTHETIC_SEED" for row in session.exec(select(ClassificationRow)).all()
        )
        receipt = session.get(ConditionReceiptRow, cid)
        assert (receipt is not None) == (stage != "after_docs")
        current_run = session.get(RunRow, run.run_id)
        assert current_run.tokens_in == current_run.tokens_out == 0
    if stage == "after_docs":
        assert not facts.approval_conditions
    else:
        assert facts.approval_conditions[0].cond_id.startswith(cid + ":cond:")
    if stage == "after_review":
        results = repo.findings(cid)
        assert len({finding.check_id for finding in results}) == 20
        assert all(finding.producer.kind != "human" for finding in results)
        assert repo.report(cid).verdict.value == "escalate"
    else:
        assert repo.findings(cid) == []


def test_same_hash_attachment_has_distinct_ledger_and_original_page_ranges(tmp_path, corpus):
    repo, cid, _run, seed = fresh(tmp_path, corpus, "dev-001")
    seed_case(repo, cid, seed)
    docs = DocFieldService(repo)
    assert docs.missing_required(cid) == {}
    facts = repo.facts(cid)
    attached = next(doc for doc in facts.documents if doc.source_doc_id is not None)
    parent = next(doc for doc in facts.documents if doc.doc_id == attached.source_doc_id)
    assert attached.sha256 == parent.sha256 and attached.doc_id != parent.doc_id
    assert attached.source_pages == [2, 3]
    assert facts.resolutions[0].doc_id == attached.doc_id
    assert facts.signed_loan_contract().doc_id == parent.doc_id
    assert len(docs.documents(cid)) == 11


def test_historical_invoice_registry_identity_is_not_remapped_to_current_case(tmp_path, corpus):
    repo, cid, _run, seed = fresh(tmp_path, corpus, "dev-018")
    historical = seed["facts"]["invoice_registry"][0]["case_id"]
    seed_case(repo, cid, seed)
    assert repo.facts(cid).invoice_registry[0].case_id == historical != cid


@pytest.mark.parametrize("existing", ["field", "submission", "classification", "finding"])
def test_seed_refuses_any_existing_activity_without_overwriting(tmp_path, corpus, existing):
    repo, cid, run, seed = fresh(tmp_path, corpus)
    docs = DocFieldService(repo)
    document = docs.documents(cid)["D01"]
    with transaction(repo.engine) as session:
        if existing == "field":
            row = FieldValueRow(case_id=cid, doc_id=document.doc_id, key="approval_no", payload='{"preserve":true}')
        elif existing == "submission":
            row = FieldSubmissionRow(
                case_id=cid,
                doc_id=document.doc_id,
                key="approval_no",
                actor="doc_clerk",
                at="synthetic-time",
                input_json="{}",
                accepted=False,
                code="E_UNGROUNDED",
                reason="保留拒收历史",
            )
        elif existing == "classification":
            row = ClassificationRow(
                case_id=cid, doc_id=document.doc_id, actor="doc_clerk", at="synthetic-time", payload="{}"
            )
        else:
            finding = Finding(
                case_id=cid,
                check_id="C-APR-001",
                status=FindingStatus.NEEDS_HUMAN,
                severity=Severity.BLOCKER,
                title="合成既有结论",
                message="必须保留",
                producer=Producer(kind="rule", name="synthetic-regression"),
            )
            row = FindingRow(
                finding_id=finding.finding_id,
                case_id=cid,
                check_id=finding.check_id,
                subject_key=finding.subject_key,
                run_id=run.run_id,
                payload=finding.model_dump_json(),
            )
        session.add(row)
    before = repo.facts(cid).model_dump_json()
    with pytest.raises(ValueError, match="不得覆盖"):
        seed_case(repo, cid, seed)
    assert repo.facts(cid).model_dump_json() == before


@pytest.mark.parametrize("flag", ["synthetic", "truth_mode", "model"])
def test_seed_requires_explicit_mode_and_never_calls_model(tmp_path, corpus, flag):
    repo, cid, _run, seed = fresh(tmp_path, corpus)
    if flag == "model":
        repo.settings.llm_enabled = True
        seed["stage"] = "after_review"
    else:
        seed[flag] = False
    with pytest.raises(ValueError):
        seed_case(repo, cid, seed)
    with Session(repo.engine) as session:
        assert not session.exec(select(FieldValueRow)).all()


def test_invalid_duplicate_physical_mapping_rejected_before_mutation(tmp_path, corpus):
    repo, cid, _run, seed = fresh(tmp_path, corpus)
    seed = copy.deepcopy(seed)
    seed["facts"]["documents"][1]["file_name"] = seed["facts"]["documents"][0]["file_name"]
    with pytest.raises(ValueError, match="映射"):
        seed_case(repo, cid, seed)
    with Session(repo.engine) as session:
        assert not session.exec(select(FieldValueRow)).all()


def test_nonisolated_database_and_second_run_cannot_be_seeded(tmp_path, corpus):
    repo, cid, run, seed = fresh(tmp_path, corpus)
    with transaction(repo.engine) as session:
        previous = session.get(RunRow, run.run_id)
        previous.status = "failed"
        case = session.get(CaseRow, cid)
        case.status = "failed"
        session.add(previous)
        session.add(case)
    begin_agent_run(repo, cid)
    with pytest.raises(ValueError, match="隔离评测库"):
        seed_case(repo, cid, seed)
