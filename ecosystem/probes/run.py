"""Run six local asset probes. No publishing, real models, or sealed materials."""

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from ecosystem.validate import validate

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "ecosystem/assets"


async def run():
    version = importlib.metadata.version("openjiuwen")
    if version != "0.1.22":
        raise RuntimeError(f"This probe requires actual SDK 0.1.22; got {version}")
    assert validate(ROOT) == []
    results = {}
    from openjiuwen.agent_teams.workflow.engine import MockBackend, run_workflow

    from scripts.flow_smoke import fixtures, workflow_args

    for with_human in (False, True):
        result = await run_workflow(
            str(ASSETS / "loan-disbursement-review/scripts/workflow.py"),
            args=workflow_args("SYNTHETIC-ASSET-PROBE"),
            backend=MockBackend(fixtures=fixtures(with_human=with_human)),
            strict=True,
        )
        assert result["case_id"] == "SYNTHETIC-ASSET-PROBE"
    results["loan-disbursement-review"] = {
        "status": "passed",
        "profile": "real_sdk_mock_backend",
        "branches": ["no_pending", "scripted_human"],
        "business_tool_calls": 0,
        "limitation": "只证明真实SDK加载/分支执行，未运行模型或实际人审",
    }
    team = json.loads((ASSETS / "corporate-loan-review-team/manifest.json").read_text())
    assert len(team["agents"]) == 6 and "leader" in team["agents"]
    results["corporate-loan-review-team"] = {
        "status": "passed",
        "profile": "canonical_role_asset_check",
        "native_run": "not_verified",
        "limitation": "未在JiuwenSwarm安装，未运行一案到草稿",
    }
    with tempfile.TemporaryDirectory(prefix="lr-ecosystem-") as temporary:
        tmp = Path(temporary)
        for package, script in (
            ("strict-confirm-rail", "fake_transfer.py"),
            ("cn-amount-date-check", "amount_date.py"),
            ("evidence-grounded-extraction", "grounding.py"),
        ):
            command = [sys.executable, str(ASSETS / package / "scripts" / script)]
            if script != "fake_transfer.py":
                command.append("--self-test")
            env = {key: value for key, value in os.environ.items() if key in {"PATH", "HOME", "SYSTEMROOT", "TMPDIR"}}
            completed = subprocess.run(command, cwd=tmp, env=env, text=True, capture_output=True, timeout=45)
            assert completed.returncode == 0, completed.stderr
            unit = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", str(ASSETS / package / "tests")],
                cwd=tmp,
                env=env,
                text=True,
                capture_output=True,
                timeout=45,
            )
            assert unit.returncode == 0, unit.stderr
            results[package] = {
                "status": "passed",
                "profile": "standalone_no_business_import",
                "stdout": completed.stdout.strip(),
                "unit_test_result": unit.stderr.strip(),
            }
        # Real stdio server and real MCP client; miniature PDF is authored here,
        # without reading any dataset or ground truth. CWD has no .env file.
        from fastmcp import Client
        from fastmcp.client.transports import StdioTransport
        from reportlab.pdfgen.canvas import Canvas

        case = tmp / "synthetic-case"
        (case / "docs").mkdir(parents=True)
        canvas = Canvas(str(case / "docs/material.pdf"), invariant=1)
        canvas.drawString(40, 750, "SYNTHETIC MATERIAL; NUMBER SYN-001")
        canvas.save()
        (case / "manifest.json").write_text(json.dumps({"review_date": "2026-12-07"}))
        config = json.loads((ASSETS / "loan-review-mcp/mcp.standalone.json").read_text())
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(ROOT / "src"),
            "LR_HOME": str(tmp / "state"),
            "LR_ALLOWED_ROOTS": str(case),
            "LR_MCP_EXPLICIT_CONFIG": "1",
            "LLM_ENABLED": "false",
            "TOOL_MODELS_ENABLED": "false",
            "LR_MODEL_JUDGE": "null",
            "LR_MODEL_VLM": "null",
            "OCR_BACKEND": "none",
            "SKILL_EVOLUTION_ENABLED": "false",
        }
        args = [arg.replace("${LR_ROLE}", "doc_clerk").replace("${LR_CASE_PATH}", str(case)) for arg in config["args"]]
        transport = StdioTransport(sys.executable, args=args, env=env, cwd=str(tmp))
        async with Client(transport) as client:
            listed = sorted(tool.name for tool in await client.list_tools())
            expected = json.loads((ASSETS / "loan-review-mcp/roles.json").read_text())["doc_clerk"]
            assert listed == sorted(expected)
            response = await client.call_tool("field_spec", {"doc_type": "loan_contract"})
            assert response.data["ok"] and response.data["data"]["fields"]
        results["loan-review-mcp"] = {
            "status": "passed",
            "profile": "real_stdio_mcp",
            "role": "doc_clerk",
            "visible_tools": listed,
            "call": "field_spec(loan_contract)",
            "native_host": "not_verified",
            "ask_sidechannel": "unavailable_fail_closed",
        }
    hashes = {
        str(p.relative_to(ASSETS)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(ASSETS.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }
    return {
        "schema": "local-ecosystem-probes-v1",
        "sdk": version,
        "model_calls": 0,
        "hub_published": False,
        "native_host_validated": False,
        "results": results,
        "asset_sha256": hashes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError("Choose a new report path; evidence is not overwritten")
    report = asyncio.run(run())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {"sdk": report["sdk"], "passed": len(report["results"]), "model_calls": 0, "report": str(args.out)},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
