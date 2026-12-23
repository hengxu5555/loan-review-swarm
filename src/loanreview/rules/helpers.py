"""Pure helpers shared by deterministic checks."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from loanreview.extraction.normalizers import normalize_account as canonical_account
from loanreview.extraction.normalizers import normalize_org_name as canonical_org_name
from loanreview.schemas import CaseFacts, CheckSpec, DocType, Evidence, Fact, Finding, FindingStatus, Producer


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def normalize_org_name(name: str) -> str:
    return canonical_org_name(name)


def normalize_account(no: str) -> str:
    return canonical_account(no)


def result(
    spec: CheckSpec,
    ctx: CaseFacts,
    status: FindingStatus,
    title: str,
    message: str,
    *,
    expected: str | None = None,
    actual: str | None = None,
    evidence: list[Evidence | None] | None = None,
    subject_key: str = "case",
    confidence: float | None = None,
) -> Finding:
    return Finding(
        case_id=ctx.case_id,
        check_id=spec.check_id,
        check_version=spec.version,
        status=status,
        severity=spec.severity,
        title=title,
        message=message,
        expected=expected,
        actual=actual,
        evidence=[e for e in (evidence or []) if e is not None],
        producer=Producer(
            kind="rule" if spec.kind.value == "deterministic" else "semantic", name=spec.check_id, version=spec.version
        ),
        subject_key=subject_key,
        confidence=confidence,
    )


def missing_doc(spec: CheckSpec, ctx: CaseFacts, doc_type: DocType, why: str) -> Finding:
    return result(
        spec,
        ctx,
        FindingStatus.FAIL,
        f"缺少材料：{doc_type.value}",
        why,
        expected=f"应提供：{doc_type.value}",
        actual="未提供",
        subject_key=f"document:{doc_type.value}",
    )


def not_applicable(spec: CheckSpec, ctx: CaseFacts, why: str) -> Finding:
    return result(spec, ctx, FindingStatus.NOT_APPLICABLE, "不适用", why)


def missing_field(
    spec: CheckSpec, ctx: CaseFacts, label: str, fact: Fact[Any], subject_key: str | None = None
) -> Finding:
    return result(
        spec,
        ctx,
        FindingStatus.NEEDS_HUMAN,
        f"未能可靠识别：{label}",
        f"未能可靠识别“{label}”，需人工核对原件。",
        evidence=[fact.evidence],
        subject_key=subject_key or label,
    )


def reliable(fact: Fact[Any]) -> bool:
    return fact.present and fact.confidence >= 0.8


def compare(
    spec: CheckSpec, ctx: CaseFacts, key: str, label: str, facts: list[Fact[Any]], ok: bool, expected: str, actual: str
) -> Finding:
    missing = [f for f in facts if not reliable(f)]
    if missing:
        return missing_field(spec, ctx, label, missing[0], key)
    evidence = [f.evidence for f in facts]
    if ok and not any(evidence):
        return result(spec, ctx, FindingStatus.NEEDS_HUMAN, label, "缺少可追溯原文证据。", subject_key=key)
    return result(
        spec,
        ctx,
        FindingStatus.PASS if ok else FindingStatus.FAIL,
        label,
        f"{label}：{'符合要求' if ok else '不符合要求'}。",
        expected=expected,
        actual=actual,
        evidence=evidence,
        subject_key=key,
    )


def split_names(value: str | None) -> list[str]:
    return [normalize_org_name(x) for x in re.split(r"[,，;；、]", value or "") if x.strip()]
