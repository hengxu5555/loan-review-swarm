"""EVL-T9: calibrated scoring adapter. Never invent human labels or agreement."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field

from evals.artifacts import load_json, require_development_path

from .common import Metric, metric


class ExplanationScore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accuracy: int = Field(ge=1, le=5)
    specificity: int = Field(ge=1, le=5)
    actionability: int = Field(ge=1, le=5)
    no_fabrication: int = Field(ge=1, le=5)
    score: int = Field(ge=1, le=5)
    reason: str = Field(min_length=1, max_length=1500)


def weighted_kappa(human: list[int], judge: list[int]) -> float | None:
    if len(human) != len(judge) or not human:
        return None
    if any(type(value) is not int or value not in range(1, 6) for value in [*human, *judge]):
        raise ValueError("评分只能为 1 至 5 的整数")
    n = len(human)
    observed = sum((a - b) ** 2 for a, b in zip(human, judge, strict=True)) / n
    expected = sum((a - b) ** 2 for a in human for b in judge) / (n * n)
    return 1 - observed / expected if expected else None


def calibrate(records: list[dict[str, Any]]) -> dict[str, Any]:
    if (
        len(records) < 20
        or len({record.get("note_id") for record in records}) != len(records)
        or any(
            not record.get("note_id")
            or record.get("human_labeled") is not True
            or not str(record.get("labeled_by", "")).strip()
            for record in records
        )
    ):
        return {"enabled": False, "kappa": None, "n": len(records), "reason": "至少需要20条不同说明的实际人工署名标注"}
    kappa = weighted_kappa([record["human_score"] for record in records], [record["judge_score"] for record in records])
    return {
        "enabled": kappa is not None and kappa >= 0.6,
        "kappa": kappa,
        "n": len(records),
        "reason": None if kappa is not None and kappa >= 0.6 else "一致性未达到0.6或退化样本无法估计",
        "labels_sha256": hashlib.sha256(json.dumps(records, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
    }


def grade(
    notes: list[dict[str, Any]],
    *,
    judge: Callable[[str, dict[str, Any]], Any] | None = None,
    labels: list[dict[str, Any]] | None = None,
    seed: int = 0,
) -> dict[str, Metric]:
    calibration = calibrate(labels or [])
    if not calibration["enabled"]:
        return {"explanation_quality": metric(None, reason=calibration["reason"], details=calibration)}
    if judge is None:
        return {"explanation_quality": metric(None, reason="未配置并显式提供评分模型适配器", details=calibration)}
    # Each case contributes at most five actual annotations, total at most fifty.
    groups: dict[str, list[dict[str, Any]]] = {}
    for note in notes:
        groups.setdefault(str(note.get("case_id", "unknown")), []).append(note)
    rng = random.Random(seed)
    sample = [note for key in sorted(groups) for note in rng.sample(groups[key], min(5, len(groups[key])))][:50]
    prompt = Path(__file__).with_name("prompts").joinpath("explanation.md").read_text(encoding="utf-8")
    scores = []
    for note in sample:
        value = ExplanationScore.model_validate(judge(prompt, note))
        scores.append(1 if value.no_fabrication == 1 else value.score)
    return {
        "explanation_quality": metric(
            sum(scores) / len(scores) if scores else None,
            reason="无成员说明可评分",
            details={"calibration": calibration, "samples": len(scores), "scores": scores},
        )
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="说明评分器校准；不生成或假设人工标签")
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--labels", type=Path)
    args = parser.parse_args()
    if args.labels is None:
        logger.info("未校准：缺少实际人工署名标签；Kappa 未观测")
        return 2
    path = require_development_path(args.labels)
    values = (
        [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        if path.suffix == ".jsonl"
        else load_json(path)
    )
    result = calibrate(values)
    logger.info("校准结果：{}", json.dumps(result, ensure_ascii=False))
    return 0 if result["enabled"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
