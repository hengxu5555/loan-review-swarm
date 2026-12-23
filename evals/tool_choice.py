"""TL-T16/L2: model selection is separate from fixture/schema validation."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from loguru import logger
from pydantic import BaseModel, ConfigDict, ValidationError

from loanreview.config import Settings as ClientSettings
from loanreview.harness.roles import load_all
from loanreview.harness.run_case import configured
from loanreview.harness.settings import Settings
from loanreview.llm.structured import StructuredClient
from loanreview.schemas.tool_io import TOOL_INPUTS

from .artifacts import ROOT, require_development_path
from .graders.common import metric, ratio
from .report import provenance, summarize, write_report


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str
    arguments: dict[str, Any]


def validate_cases(cases: list[dict[str, Any]], *, full_suite: bool = True) -> None:
    if full_suite and Counter(case["expected_tool"] for case in cases) != Counter(dict.fromkeys(TOOL_INPUTS, 2)):
        raise ValueError("工具选择套件必须每个工具恰有两条独立用例")
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("用例编号重复")
    for case in cases:
        expected, role = case["expected_tool"], load_all()[case["role"]]
        if expected not in role.tools or expected in case["question"]:
            raise ValueError("用例泄露目标工具名或角色无权使用")
        TOOL_INPUTS[expected].model_validate(case["expected_arguments"])


def grade_choice(case: dict[str, Any], value: Any) -> dict[str, Any]:
    try:
        choice = Choice.model_validate(value)
        if choice.tool not in load_all()[case["role"]].tools:
            return {"correct": False, "reason": "工具不属于角色可见集合"}
        args = TOOL_INPUTS[choice.tool].model_validate(choice.arguments).model_dump(mode="json")
    except (ValidationError, KeyError):
        return {"correct": False, "reason": "工具名或必填参数不符合契约"}
    expected = case["expected_arguments"]
    # Context identity must never be supplied by a different model-chosen actor/case.
    bound = all(args.get(key) == expected[key] for key in ("actor", "case_id") if key in expected)
    return {
        "correct": choice.tool == case["expected_tool"] and bound,
        "reason": "正确工具与完整参数" if choice.tool == case["expected_tool"] and bound else "工具或身份参数不符",
    }


def run_tool_choice(
    *,
    cases_dir: Path = Path("evals/cases/tool_use"),
    out_dir: Path = Path("evals/reports/v2"),
    settings: Settings | None = None,
    execute_models: bool = False,
    chooser: Callable[[dict[str, Any]], Any] | None = None,
) -> tuple[Path, dict[str, Any]]:
    cases = [yaml.safe_load(path.read_text()) for path in sorted(require_development_path(cases_dir).glob("*.yaml"))]
    validate_cases(cases)
    try:
        settings = settings or Settings()
    except ValidationError:
        settings = None
    client = None
    if chooser is None and execute_models and settings is not None and configured(settings):
        alias = settings.main
        client = StructuredClient(
            ClientSettings(
                _env_file=None,
                llm_enabled=True,
                llm_api_base=alias.api_base,
                llm_api_key=alias.api_key,
                llm_model_main=alias.model,
                llm_provider=alias.provider,
                llm_cache=False,
                var_dir=out_dir / "model_cache",
            )
        )
    descriptions = json.loads((ROOT / "src/loanreview/mcp_server/tool_descriptions.json").read_text())
    prompt = (ROOT / "evals/graders/prompts/tool_choice.md").read_text()
    rows: list[dict[str, Any]] = []
    result: dict[str, Any]
    for case in cases:
        usage: dict[str, int] = {}
        visible = load_all()[case["role"]].tools
        data = {
            "role": case["role"],
            "question": case["question"],
            "known": case["known"],
            "tools": [
                {"name": name, "description": descriptions[name], "schema": TOOL_INPUTS[name].model_json_schema()}
                for name in visible
            ],
        }
        # Expected labels and fixture IDs are never given to the chooser.
        if chooser is None and client is None:
            result = {"correct": None, "reason": "未运行模型选择；静态schema通过不算工具选择准确率"}
            run: dict[str, Any] = {"status": "not_configured", "model_executed": False}
        else:
            try:
                if chooser is not None:
                    value = chooser(data)
                else:
                    assert client is not None
                    answer = client.call(schema=Choice, prompt=prompt, data=data)
                    value = answer.value.model_dump()
                    usage = {"tokens_in": answer.usage.input_tokens, "tokens_out": answer.usage.output_tokens}
                result = grade_choice(case, value)
                run = {"status": "completed", "model_executed": client is not None, **usage}
            except Exception:
                result = {"correct": None, "reason": "选择器调用失败，无可评分模型输出"}
                run = {"status": "failed", "model_executed": False, "model_attempted": client is not None}
        rows.append(
            {
                "case_id": case["id"],
                "repeat": 1,
                "run": run,
                "result": result,
                "metrics": {
                    "tool_choice_accuracy": metric(result["correct"], reason=result["reason"]),
                    "tokens_in": metric(usage.get("tokens_in"), reason="没有可信模型用量"),
                    "tokens_out": metric(usage.get("tokens_out"), reason="没有可信模型用量"),
                },
            }
        )
    known = [row for row in rows if row["result"]["correct"] is not None]
    accuracy = ratio(sum(row["result"]["correct"] for row in known), len(known))
    passed = accuracy["value"] is not None and accuracy["value"] >= 0.9 and len(known) == len(rows)
    report: dict[str, Any] = {
        "schema": "loanreview-evaluation-v2",
        "scope": "tool-choice-v2",
        "split": "dev",
        "execution": "explicit_test_double"
        if chooser is not None
        else "actual_sdk"
        if any(row["run"].get("model_executed") for row in rows)
        else "model_attempt_failed"
        if client is not None
        else "not_run",
        "provenance": provenance(settings),
        "cases": rows,
        "summary": summarize(rows),
        "static_validation": {"cases": len(cases), "tools": 25, "schema_valid": True, "is_model_metric": False},
        "limitations": ["静态契约验证与模型选工具准确率分开；用例答案不发送给模型。"],
        "gate": {
            "passed": passed,
            "exit_code": 0 if passed else 1 if known else 2,
            "failures": [] if passed or not known else ["工具选择准确率未达到90%或运行不完整"],
            "unobserved": [] if known else ["全部模型选择结果未观测"],
        },
    }
    target = (
        require_development_path(out_dir) / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ-tool-choice") / "report.json"
    )
    return write_report(report, target), report


def main() -> int:
    parser = argparse.ArgumentParser(description="50条实际工具选择场景；无模型不计准确率")
    parser.add_argument("--cases-dir", type=Path, default=Path("evals/cases/tool_use"))
    parser.add_argument("--out-dir", type=Path, default=Path("evals/reports/v2"))
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    path, report = run_tool_choice(cases_dir=args.cases_dir, out_dir=args.out_dir, execute_models=args.execute)
    logger.info("工具选择报告：{}", path)
    return int(report["gate"]["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
