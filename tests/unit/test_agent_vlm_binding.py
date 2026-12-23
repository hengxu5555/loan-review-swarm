from pathlib import Path

import pytest
from PIL import Image
from sqlmodel import Session

from loanreview.config import Settings
from loanreview.docs.errors import DocFieldError
from loanreview.docs.service import DocFieldService
from loanreview.llm.structured import Usage
from loanreview.schemas import BBox, TextBlock
from loanreview.store.agent_store import begin_agent_run, open_agent_case
from loanreview.store.db import transaction
from loanreview.store.models import CaseRow, RunRow
from loanreview.store.repository import Repository


def prepare(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    Image.new("RGB", (400, 400), "white").save(source / "page.png")
    repo = Repository(
        Settings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/db.sqlite",
            var_dir=tmp_path / "var",
            lr_allowed_roots=str(tmp_path),
            ocr_backend="vlm",
            llm_enabled=False,
        )
    )
    cid = open_agent_case(repo, source, "2026-09-10")
    run = begin_agent_run(repo, cid)
    return repo, cid, run, DocFieldService(repo)


def test_vlm_callback_keeps_cost_on_original_run_after_binding_changes(tmp_path, monkeypatch):
    repo, cid, old_run, docs = prepare(tmp_path)
    captured = []
    next_runs = []

    class Adapter:
        fingerprint = "isolated-mock-vlm-binding"

        def __init__(self, settings, *, before_request, usage_sink):
            self.before_request, self.usage_sink = before_request, usage_sink
            captured.append(self)

        def recognize(self, image_path, doc_id, page, page_size_pt):
            self.before_request()
            with transaction(repo.engine) as session:
                run = session.get(RunRow, old_run.run_id)
                run.status = "completed"
                case = session.get(CaseRow, cid)
                case.status = "drafted"
                session.add(run)
                session.add(case)
            next_runs.append(begin_agent_run(repo, cid))
            self.usage_sink(Usage(input_tokens=11, output_tokens=7, attempts=1))
            return [
                TextBlock(
                    doc_id=doc_id,
                    page=page,
                    block_id="synthetic-vlm",
                    bbox=BBox(x0=1, y0=1, x1=80, y1=20),
                    text="模拟图像转写，不是实际模型调用",
                    source="ocr",
                    confidence=0.91,
                )
            ]

    monkeypatch.setattr("loanreview.parsing.vlm.VLMOCR", Adapter)
    assert docs.lines(cid, "D01", 1)[0].source == "ocr"
    with Session(repo.engine) as session:
        original, current = session.get(RunRow, old_run.run_id), session.get(RunRow, next_runs[0].run_id)
        assert (original.tokens_in, original.tokens_out) == (11, 7)
        assert (current.tokens_in, current.tokens_out) == (0, 0)
    with pytest.raises(DocFieldError) as expired:
        captured[0].before_request()
    assert expired.value.code == "E_STATE"


@pytest.mark.parametrize("state", ["budget", "decided"])
def test_vlm_rejects_invalid_context_before_adapter_or_network(tmp_path, monkeypatch, state):
    repo, cid, run, docs = prepare(tmp_path)
    with transaction(repo.engine) as session:
        if state == "budget":
            row = session.get(RunRow, run.run_id)
            row.tokens_in = repo.settings.swarm_token_budget
        else:
            row = session.get(CaseRow, cid)
            row.status = "decided"
        session.add(row)

    def forbidden(*args, **kwargs):
        pytest.fail("invalid context must not construct a model adapter")

    monkeypatch.setattr("loanreview.parsing.vlm.VLMOCR", forbidden)
    with pytest.raises(DocFieldError) as failure:
        docs.lines(cid, "D01", 1)
    assert failure.value.code == ("E_LIMIT" if state == "budget" else "E_STATE")


@pytest.mark.parametrize("usage", [Usage(attempts=1), Usage(11, 7, attempts=2, verified=False)])
def test_unknown_vlm_usage_stops_original_run_and_future_requests(tmp_path, monkeypatch, usage):
    from loanreview.harness.budget import BudgetCheckpoint
    from loanreview.swarm.control import RunControl

    repo, cid, run, docs = prepare(tmp_path)
    captured = []

    class Adapter:
        fingerprint = "explicit-unknown-usage"

        def __init__(self, settings, *, before_request, usage_sink):
            self.before_request, self.usage_sink = before_request, usage_sink
            captured.append(self)

        def recognize(self, *args):
            self.before_request()
            self.usage_sink(usage)
            pytest.fail("unknown usage must not yield usable text")

    monkeypatch.setattr("loanreview.parsing.vlm.VLMOCR", Adapter)
    with pytest.raises(DocFieldError, match="不可核实"):
        docs.lines(cid, "D01", 1)
    with Session(repo.engine) as session:
        stored = session.get(RunRow, run.run_id)
        assert stored.status == "failed"
        assert (stored.tokens_in, stored.tokens_out) == (usage.input_tokens, usage.output_tokens)
    with pytest.raises(DocFieldError, match="失效"):
        captured[0].before_request()
    control = RunControl(600000)
    BudgetCheckpoint(repo, run.run_id, control)()
    assert control.failed.is_set()
