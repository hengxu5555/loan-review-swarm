"""Run existing local checks in a fresh output directory without enabling model requests."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pytest_summary(path: Path) -> dict | None:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
    if not suites:
        return None
    return {
        **{key: sum(int(suite.get(key, 0)) for suite in suites) for key in ("tests", "failures", "errors", "skipped")},
        "seconds": round(sum(float(suite.get("time", 0)) for suite in suites), 3),
    }


def plan(output: Path, *, prepare_data: bool = False) -> list[tuple[str, list[str]]]:
    # Preserve the selected virtualenv path. resolve() can follow the Python
    # symlink out of the environment and silently select different dependencies.
    python = sys.executable
    commands = []
    if prepare_data:
        commands += [
            (f"generate-{split}", [python, "-m", "datagen.generate", "--split", split, "--out", "data"])
            for split in ("dev", "evolution")
        ]
        commands.append(("generate-v2", [python, "-m", "datagen.build", "--out", "data/v2"]))
        commands.append(("verify-v2-generation", [
            python, "-m", "datagen.verify", "--root", "data/v2",
            "--out", str(output / "generation-evidence.json"),
            "--hashes-out", str(output / "generation-hashes.json"), "--rebuild-compare",
        ]))
    generation_check = [python, "scripts/check_generation.py", "--out", str(output / "generation.json")]
    if prepare_data:
        generation_check += [
            "--evidence", str(output / "generation-evidence.json"),
            "--hashes", str(output / "generation-hashes.json"),
        ]
    commands += [
        ("ruff", [python, "-m", "ruff", "check", "src", "tests", "datagen", "evals", "scripts", "flows"]),
        ("mypy", [python, "-m", "mypy", "src/loanreview/schemas", "src/loanreview/rules", "src/loanreview/policy"]),
        ("pytest", [python, "-m", "pytest", "-q", f"--junitxml={output / 'pytest.xml'}"]),
        ("v2-generation", generation_check),
        (
            "static-graders",
            [python, "-m", "pytest", "-q", "tests/evals/test_result_graders.py", "tests/evals/test_process_graders.py"],
        ),
        ("team-skill", [python, "scripts/build_swarm_skill.py", "--check"]),
        ("skills", [python, "scripts/check_skills.py"]),
        ("mcp-config", [python, "-m", "loanreview.mcp_server", "--check"]),
        ("real-tools", [python, "scripts/agent_service_smoke.py", "--out", str(output / "tool-smoke")]),
        (
            "dev-baseline",
            [
                python,
                "-m",
                "evals.runner",
                "--split",
                "dev",
                "--mode",
                "pipeline",
                "--output-dir",
                str(output / "evals"),
            ],
        ),
        ("oss", [python, "scripts/check_oss.py"]),
        ("loc", [python, "scripts/count_loc.py", "--out", str(output / "source-lines.json")]),
        ("workswarm-probe", [python, "scripts/probe_workswarm.py", "--out", str(output / "workswarm.json")]),
    ]
    return commands


def run(output: Path, *, prepare_data: bool = False) -> dict:
    output = output.expanduser().resolve()
    if output.exists():
        raise ValueError("验收输出目录必须不存在；不覆盖已有报告")
    if not prepare_data and not (ROOT / "data/dev/dev-001").is_dir():
        raise ValueError("缺少合成dev材料；如需生成请显式传 --prepare-data（仅dev/evolution）")
    output.mkdir(parents=True, mode=0o700)
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(("LR_MODEL_", "LLM_")) or key in {"MCP_TOKEN", "LR_TRACING"}:
            del env[key]
    env.update(
        PYTHONPATH=os.pathsep.join([str(ROOT / "src"), str(ROOT)]),
        LLM_ENABLED="false",
        LR_TOOL_MODELS_ENABLED="false",
        SWARM_ENABLED="false",
        LR_HOME=str(output / "lr"),
        VAR_DIR=str(output / "var"),
        DB_URL=f"sqlite:///{output / 'acceptance.db'}",
        OCR_BACKEND="none",
        LR_ALLOWED_ROOTS=os.pathsep.join(str(ROOT / "data" / split) for split in ("dev", "evolution")),
    )
    results = []
    for name, command in plan(output, prepare_data=prepare_data):
        start = time.monotonic()
        with (output / f"{name}.log").open("wb") as log:
            completed = subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=False)
        results.append(
            {
                "name": name,
                "exit_code": completed.returncode,
                "seconds": round(time.monotonic() - start, 3),
                "log": f"{name}.log",
            }
        )
        print(f"{name}: {'passed' if completed.returncode == 0 else 'failed'}", flush=True)
        if completed.returncode:
            break
    passed = len(results) == len(plan(output, prepare_data=prepare_data)) and all(
        row["exit_code"] == 0 for row in results
    )
    result = {
        "profile": "local_offline_acceptance",
        "generated_at": datetime.now(UTC).isoformat(),
        "status": "local_checks_passed" if passed else "failed",
        "model_requests_enabled": False,
        "quality_acceptance": "not_certified_by_local_checks",
        "lock_sha256": hashlib.sha256((ROOT / "uv.lock").read_bytes()).hexdigest(),
        "steps": results,
        "pytest": pytest_summary(output / "pytest.xml"),
        "unverified": [
            "真实模型质量与预算",
            "WorkSwarm桌面宿主确认",
            "本地私有禁用词名单扫描",
            "公司许可/参赛申报/原创占比人工声明",
            "视频彩排与发布CI",
        ],
    }
    (output / "acceptance.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--prepare-data", action="store_true", help="显式重建旧版与v2合成dev/evolution；不生成test")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps(plan(args.out.resolve(), prepare_data=args.prepare_data), ensure_ascii=False, indent=2))
        return 0
    result = run(args.out, prepare_data=args.prepare_data)
    return int(result["status"] != "local_checks_passed")


if __name__ == "__main__":
    raise SystemExit(main())
