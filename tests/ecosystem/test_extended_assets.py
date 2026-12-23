"""WS5 P1/P2: real local adapters, explicit scopes, no model or sealed input."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "ecosystem/assets"


def load(asset, script):
    folder = ASSETS / asset / "scripts"
    sys.path.insert(0, str(folder))
    spec = importlib.util.spec_from_file_location(script, folder / (script + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[script] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def materials(tmp_path):
    from reportlab.pdfgen.canvas import Canvas

    folder = tmp_path / "materials"
    folder.mkdir()
    pdf = Canvas(str(folder / "contract.pdf"), invariant=1)
    for text in ("Contract number: SYN-001", "Payment reference: PAY-SYN-002"):
        pdf.drawString(40, 750, text)
        pdf.showPage()
    pdf.save()
    return folder


def test_ten_assets_and_expert_bindings():
    from ecosystem.validate import validate

    assert validate(ROOT) == []
    assert len(list(ASSETS.iterdir())) == 10
    for name, role in (("loan-document-clerk", "doc_clerk"), ("payment-purpose-reviewer", "payment_reviewer")):
        manifest = json.loads((ASSETS / name / "manifest.json").read_text())
        assert manifest["package_type"] == "agent_template"
        assert manifest["metadata"]["loanreview_role"] == role
        connector = json.loads((ASSETS / name / "connectors/lr/mcp.json").read_text())
        assert connector["args"][connector["args"].index("--role") + 1] == role
        assert "--grant-file" in connector["args"]
        assert "--case-path" not in connector["args"]


def test_reader_pages_refs_search_and_change_rejection(materials, tmp_path):
    api = load("evidence-doc-reader", "reader")
    with api.DocumentReader(materials, cache_dir=tmp_path / "cache") as reader:
        docs = reader.documents()
        assert len(docs) == 1 and docs[0]["pages"] == 2
        page1 = reader.read("D01", [1])
        page2 = reader.read("D01", [2])
        assert page1["lines"][0]["ref"] == "D01:L1.1"
        assert page2["lines"][0]["ref"] == "D01:L2.1"
        assert "PAY-SYN-002" in reader.search("PAY-SYN-002")["matches"][0]["text"]
        assert reader.validate("D01", ["D01:L2.1"], "PAY-SYN-002")["accepted"]
        assert not reader.validate("D01", ["D01:L1.1"], "PAY-SYN-002")["accepted"]
        assert not reader.validate("D01", ["D02:L2.1"], "PAY-SYN-002")["accepted"]
        assert reader.page_image("D01", 2).is_file()
        with pytest.raises(ValueError):
            reader.read("../contract.pdf", [1])
        with pytest.raises(ValueError):
            reader.read("D01", [3])
        (materials / "contract.pdf").write_bytes(b"changed")
        with pytest.raises(ValueError, match="changed"):
            reader.read("D01", [1])


def test_reader_image_needs_ocr_and_forbidden_inputs(tmp_path):
    from PIL import Image

    api = load("evidence-doc-reader", "reader")
    folder = tmp_path / "images"
    folder.mkdir()
    Image.new("RGB", (100, 100), "white").save(folder / "image.png")
    with api.DocumentReader(folder, cache_dir=tmp_path / "cache") as reader:
        page = reader.read("D01", [1])
        assert page["lines"] == [] and page["needs_ocr"] == [1]
    (folder / "linked.pdf").symlink_to(folder / "image.png")
    with pytest.raises(ValueError, match="link"):
        api.DocumentReader(folder, cache_dir=tmp_path / "cache2")


def test_reader_damaged_and_encrypted_pdf(materials, tmp_path):
    from pypdf import PdfReader, PdfWriter

    api = load("evidence-doc-reader", "reader")
    writer = PdfWriter()
    writer.append(PdfReader(materials / "contract.pdf"))
    writer.encrypt("synthetic-only")
    writer.write(materials / "encrypted.pdf")
    with pytest.raises(ValueError, match="Encrypted"):
        api.DocumentReader(materials, cache_dir=tmp_path / "cache")
    (materials / "encrypted.pdf").unlink()
    (materials / "bad.pdf").write_bytes(b"%PDF-1.7 malformed")
    with pytest.raises(ValueError):
        api.DocumentReader(materials, cache_dir=tmp_path / "cache2")


def test_reader_excess_pages_are_rejected(tmp_path):
    from reportlab.pdfgen.canvas import Canvas

    api = load("evidence-doc-reader", "reader")
    folder = tmp_path / "many"
    folder.mkdir()
    pdf = Canvas(str(folder / "many.pdf"), invariant=1)
    for _ in range(101):
        pdf.drawString(20, 20, "synthetic")
        pdf.showPage()
    pdf.save()
    with pytest.raises(ValueError, match="pages"):
        api.DocumentReader(folder, cache_dir=tmp_path / "cache")


def test_reader_rejects_untyped_refs_and_does_not_repeat_oversized_window(materials, tmp_path):
    api = load("evidence-doc-reader", "reader")
    with api.DocumentReader(materials, cache_dir=tmp_path / "cache") as reader:
        assert reader.validate("D01", [{}], "x") == {"accepted": False, "reason": "invalid_refs"}
        original, warning = reader._lines("D01", 1)
        reader._pages[("D01", 1)] = ([{**original[0], "text": "x" * 12001}], warning)
        with pytest.raises(ValueError, match="single line"):
            reader.read("D01", [1])


def test_native_validation_does_not_run_or_install_when_cli_absent(monkeypatch):
    from ecosystem.probes import native_validate

    monkeypatch.setattr(native_validate.shutil, "which", lambda name: None)

    def never(*args, **kwargs):
        raise AssertionError("No child process is authorized when CLI is absent")

    monkeypatch.setattr(native_validate.subprocess, "run", never)
    result = native_validate.inspect(execute=True)
    assert result["status"] == "not_installed" and result["cli_results"] == []
    assert not result["hub_published"] and not result["native_installation_run"]


def test_failed_shared_grant_write_revokes_partial_run(materials, tmp_path, monkeypatch):
    from sqlmodel import Session, select

    from loanreview.config import Settings
    from loanreview.store.agent_models import AgentGrantRow
    from loanreview.store.models import RunRow
    from loanreview.store.repository import Repository

    api = load("loan-review-mcp", "shared_runtime")
    repo = Repository(
        Settings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/failed.db",
            var_dir=tmp_path / "state",
            lr_allowed_roots=str(materials),
            llm_enabled=False,
        )
    )

    def fail(*args):
        raise OSError("synthetic write failure")

    monkeypatch.setattr(api, "private_json", fail)
    with pytest.raises(OSError):
        api.prepare_session(repo, materials, "2026-12-09", tmp_path / "session")
    with Session(repo.engine) as db:
        assert all(row.revoked for row in db.exec(select(AgentGrantRow)).all())
        assert all(row.status == "failed" for row in db.exec(select(RunRow)).all())


async def test_shared_grants_connect_one_run_and_fail_closed(materials, tmp_path):
    from fastmcp import Client
    from sqlmodel import Session, select

    from loanreview.config import Settings
    from loanreview.store.agent_store import revoke_agent_tokens
    from loanreview.store.models import RunRow
    from loanreview.store.repository import Repository

    api = load("loan-review-mcp", "shared_runtime")
    repo = Repository(
        Settings(
            _env_file=None,
            db_url=f"sqlite:///{tmp_path}/state.db",
            var_dir=tmp_path / "state",
            data_dir=tmp_path,
            lr_allowed_roots=str(materials),
            llm_enabled=False,
        )
    )
    manifest = api.prepare_session(repo, materials, "2026-12-09", tmp_path / "session")
    case_id, run_id = manifest["case_id"], manifest["run_id"]
    servers = []
    for role in ("doc_clerk", "payment_reviewer", "chief_reviewer"):
        grant = tmp_path / "session/grants" / (role + ".json")
        servers.append(api.server_for_grant(grant, role=role))
    with Session(repo.engine) as db:
        assert len(db.exec(select(RunRow)).all()) == 1
    async with Client(servers[0]) as clerk, Client(servers[1]) as payment, Client(servers[2]) as chief:
        assert "fields_submit" in {tool.name for tool in await clerk.list_tools()}
        assert "fields_submit" not in {tool.name for tool in await payment.list_tools()}
        for client in (clerk, payment):
            result = await client.call_tool("case_overview", {"case_id": case_id})
            assert result.data["ok"]
        wrong = await clerk.call_tool("case_overview", {"case_id": "OTHER"})
        assert not wrong.data["ok"]
        ask = await chief.call_tool("report_finalize", {"case_id": case_id, "actor": "chief_reviewer"})
        assert not ask.data["ok"]
        revoke_agent_tokens(repo, run_id)
        revoked = await clerk.call_tool("case_overview", {"case_id": case_id})
        assert not revoked.data["ok"] and revoked.data["error"]["code"] == "E_ACTOR"
    with pytest.raises(ValueError):
        api.server_for_grant(tmp_path / "session/grants/doc_clerk.json", role="payment_reviewer")
