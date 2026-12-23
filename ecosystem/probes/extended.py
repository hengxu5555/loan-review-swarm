"""WS5 P1/P2 local verification: real stdio, actual dev pages, explicit local OCR."""

import argparse
import asyncio
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from contextlib import AsyncExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "ecosystem/assets"


def module(asset, name):
    scripts = ASSETS / asset / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location("ecosystem_" + name, scripts / (name + ".py"))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def sanitized_env():
    return {key: value for key, value in os.environ.items() if key in {"PATH", "HOME", "SYSTEMROOT", "TMPDIR"}}


async def run(output: Path, dev_case: Path):
    from fastmcp import Client
    from fastmcp.client.transports import StdioTransport
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.pdfgen.canvas import Canvas
    from sqlmodel import Session, select

    from loanreview.config import Settings
    from loanreview.store.agent_store import revoke_agent_tokens
    from loanreview.store.models import RunRow
    from loanreview.store.repository import Repository
    from scripts.probe_workswarm import probe

    version = importlib.metadata.version("openjiuwen")
    if version != "0.1.22":
        raise RuntimeError("Use the explicitly validated SDK 0.1.22 environment")
    if output.exists():
        raise FileExistsError("Use a new evidence directory")
    output.mkdir(parents=True, mode=0o700)
    results = {}
    shared = module("loan-review-mcp", "shared_runtime")
    reader_api = module("evidence-doc-reader", "reader")
    conditions = module("credit-approval-conditions", "conditions")
    with tempfile.TemporaryDirectory(prefix="lr-extended-") as temporary:
        temporary = Path(temporary).resolve()
        materials = temporary / "materials"
        materials.mkdir()
        pdf = Canvas(str(materials / "document.pdf"), invariant=1)
        for text in ("Contract number: SYN-001", "Payment reference: PAY-SYN-002"):
            pdf.drawString(40, 750, text)
            pdf.showPage()
        pdf.save()
        repo = Repository(
            Settings(
                _env_file=None,
                db_url=f"sqlite:///{temporary}/review.db",
                var_dir=temporary / "var",
                lr_allowed_roots=str(materials),
                llm_enabled=False,
                ocr_backend="none",
            )
        )
        session = shared.prepare_session(repo, materials, "2026-12-09", temporary / "session")
        env = {
            **sanitized_env(),
            "PYTHONPATH": str(ROOT / "src"),
            "LLM_ENABLED": "false",
            "LR_TOOL_MODELS_ENABLED": "false",
            "OCR_BACKEND": "none",
        }
        clients = {}
        async with AsyncExitStack() as stack:
            for role in session["roles"]:
                args = [
                    str(ASSETS / "loan-review-mcp/scripts/shared_runtime.py"),
                    "serve",
                    "--role",
                    role,
                    "--grant-file",
                    str(temporary / "session/grants" / (role + ".json")),
                ]
                clients[role] = await stack.enter_async_context(
                    Client(StdioTransport(sys.executable, args, env=env, cwd=str(temporary)))
                )
            visible = {
                role: sorted(tool.name for tool in await client.list_tools()) for role, client in clients.items()
            }
            assert "fields_submit" in visible["doc_clerk"] and "fields_submit" not in visible["payment_reviewer"]
            responses = [
                await clients[role].call_tool("case_overview", {"case_id": session["case_id"]})
                for role in ("doc_clerk", "payment_reviewer")
            ]
            assert all(response.data["ok"] for response in responses)
            read = await clients["doc_clerk"].call_tool(
                "doc_read", {"case_id": session["case_id"], "doc": "D01", "pages": "2"}
            )
            assert read.data["ok"]
            scoped = await clients["payment_reviewer"].call_tool("case_overview", {"case_id": "OTHER"})
            ask = await clients["chief_reviewer"].call_tool(
                "report_finalize", {"case_id": session["case_id"], "actor": "chief_reviewer"}
            )
            assert not scoped.data["ok"] and not ask.data["ok"]
            revoke_agent_tokens(repo, session["run_id"])
            revoked = await clients["doc_clerk"].call_tool("case_overview", {"case_id": session["case_id"]})
            assert not revoked.data["ok"] and revoked.data["error"]["code"] == "E_ACTOR"
        with Session(repo.engine) as db:
            assert len(db.exec(select(RunRow)).all()) == 1
        results["shared_roles"] = {
            "profile": "real_stdio_mcp",
            "case_id": session["case_id"],
            "run_id": session["run_id"],
            "run_count": 1,
            "grants_issued": 6,
            "connected_roles": visible,
            "cross_case_rejected": True,
            "revocation_enforced": True,
            "unconfirmed_ask_rejected": True,
        }
        # Isolated source copy, no PYTHONPATH/loanreview: actually exercise the
        # standalone connector from a cwd unrelated to the project.
        standalone = temporary / "standalone"
        shutil.copytree(ASSETS / "evidence-doc-reader", standalone, ignore=shutil.ignore_patterns("__pycache__"))
        args = [
            "-I",
            str(standalone / "scripts/reader.py"),
            "--root",
            str(materials),
            "--cache-dir",
            str(temporary / "reader-cache"),
        ]
        # -I omits script siblings. The executable bootstrap restores only its
        # own package directory, never the project or caller's PYTHONPATH.
        async with Client(StdioTransport(sys.executable, args, env=sanitized_env(), cwd=str(temporary))) as client:
            tools = sorted(tool.name for tool in await client.list_tools())
            assert tools == ["doc_page_image", "doc_read", "doc_search", "documents", "evidence_validate"]
            read = await client.call_tool("doc_read", {"doc": "D01", "pages": [2]})
            assert read.data["lines"][0]["ref"] == "D01:L2.1"
            cite = await client.call_tool(
                "evidence_validate", {"doc": "D01", "refs": ["D01:L2.1"], "quote": "PAY-SYN-002"}
            )
            assert cite.data["accepted"]
            pixels = await client.call_tool("doc_page_image", {"doc": "D01", "page": 2})
            assert any(getattr(content, "type", None) == "image" for content in pixels.content)
        with reader_api.DocumentReader(materials, cache_dir=temporary / "render-cache") as reader:
            for page in (1, 2):
                shutil.copyfile(reader.page_image("D01", page), output / f"synthetic-page-{page}.png")
        results["evidence_doc_reader"] = {
            "profile": "isolated_real_stdio",
            "loanreview_import_required": False,
            "tools": tools,
            "pages_verified": 2,
            "image_content_returned": True,
        }
        image_dir = temporary / "scanned"
        image_dir.mkdir()
        image = Image.new("RGB", (1400, 500), "white")
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=52)
        draw.text((50, 100), "SYNTHETIC SCANNED DOCUMENT", fill="black", font=font)
        draw.text((50, 220), "REFERENCE PAY-SYN-004", fill="black", font=font)
        image.save(image_dir / "scan.png")
        from evidence_core.ocr import OCRUnavailable, TesseractOCR

        ocr = TesseractOCR(language="eng")
        try:
            languages = ocr.available_languages()
        except OCRUnavailable:
            languages = set()
        if "eng" in languages:
            with reader_api.DocumentReader(image_dir, cache_dir=temporary / "ocr-cache", ocr=ocr) as reader:
                content = reader.read("D01", [1])
                assert content["lines"] and any("PAY-SYN-004" in line["text"] for line in content["lines"])
                assert all(line["source"] == "ocr" and 0 <= line["confidence"] <= 1 for line in content["lines"])
                shutil.copyfile(reader.page_image("D01", 1), output / "synthetic-scan.png")
            results["local_ocr"] = {
                "status": "passed",
                "engine": "tesseract",
                "language": "eng",
                "lines": content["lines"],
            }
        else:
            results["local_ocr"] = {"status": "not_configured", "reason": "Tesseract eng language unavailable"}
        if not dev_case.is_dir() or "test" in dev_case.parts:
            raise ValueError("Explicit existing synthetic dev/evolution source required")
        # Only PDFs/images enter the reader; no JSON/truth input is exposed.
        chinese = TesseractOCR(language="chi_sim", tessdata_dir=str(ROOT / "var/tessdata"))
        try:
            chinese_available = "chi_sim" in chinese.available_languages()
        except OCRUnavailable:
            chinese_available = False
        with reader_api.DocumentReader(
            dev_case, cache_dir=temporary / "dev-cache", ocr=chinese if chinese_available else None
        ) as reader:
            approvals = []
            for document in reader.documents():
                short = document["doc"]
                first = reader.read(short, [1])
                if not any("批复" in line["text"] for line in first["lines"][:5]):
                    continue
                original = []
                for page in range(1, document["pages"] + 1):
                    offset = 0
                    while True:
                        content = reader.read(short, [page], offset=offset)
                        original.extend(content["lines"])
                        if content["next_offset"] is None:
                            break
                        offset = content["next_offset"]
                groups = conditions.candidates(original)
                assert groups and conditions.validate_coverage(groups, original)["covered"]
                shutil.copyfile(reader.page_image(short, 1), output / "dev-approval-page-1.png")
                approvals.append(
                    {
                        "doc": short,
                        "file_name": document["file_name"],
                        "sha256": document["sha256"],
                        "candidates": groups,
                        "source": "actual_pdf_lines",
                        "human_annotations": False,
                    }
                )
            assert approvals
            results["credit_approval_conditions"] = {
                "profile": "dev_pdf_candidate_probe",
                "case": dev_case.name,
                "approvals": approvals,
                "coverage_scope": "detected_candidates_only",
                "truth_read": False,
                "condition_recall_accuracy": None,
                "requires_full_review": True,
            }
    report = {
        "schema": "ecosystem-extended-probes-v1",
        "sdk": version,
        "model_calls": 0,
        "native_host": probe(),
        "results": results,
        "hub_published": False,
        "asset_sha256": {
            str(path.relative_to(ASSETS)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(ASSETS.rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts
        },
    }
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps({"sdk": version, "profiles": list(results), "report": str(output / "report.json"), "model_calls": 0})
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dev-case", type=Path, default=ROOT / "data/v2/dev/dev-002")
    options = parser.parse_args()
    output, dev_case = options.out.resolve(), options.dev_case.resolve()
    # The production settings module has a legacy module-level instance. Import
    # it only from a neutral directory so this offline probe cannot read .env.
    with tempfile.TemporaryDirectory(prefix="ecosystem-probe-cwd-") as neutral:
        os.chdir(neutral)
        asyncio.run(run(output, dev_case))
