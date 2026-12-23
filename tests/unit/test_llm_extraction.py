from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from loanreview.config import Settings
from loanreview.extraction.llm_fallback import extract_missing_fields
from loanreview.ingest.loader import load_case_bundle
from loanreview.llm.structured import StructuredClient
from loanreview.schemas.common import BBox, DocType
from loanreview.schemas.document import Document, ExtractedField, TextBlock


def _document() -> Document:
    return Document(
        doc_id="fixture:doc",
        case_id="fixture",
        doc_type=DocType.LOAN_CONTRACT,
        file_name="loan_contract.pdf",
        sha256="1" * 64,
        pages=2,
    )


def _block(text: str = "借款金额约定为人民币伍拾万元整。", *, confidence: float = 1) -> TextBlock:
    return TextBlock(
        doc_id="fixture:doc",
        block_id="fixture:doc:p2:1",
        page=2,
        text=text,
        bbox=BBox(x0=30, y0=40, x1=400, y1=60),
        confidence=confidence,
    )


def _proposal(**updates: Any) -> dict:
    return {
        "field_key": "amount",
        "block_id": "fixture:doc:p2:1",
        "value": "人民币伍拾万元整",
        "confidence": 0.99,
        **updates,
    }


def _client(
    tmp_path: Path, proposals: list[dict], *, status: int = 200, enabled: bool = True
) -> tuple[StructuredClient, list[dict]]:
    calls: list[dict] = []

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload)
        return httpx.Response(
            status,
            json={
                "choices": [{"message": {"content": json.dumps({"fields": proposals}, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10},
            },
        )

    settings = Settings(
        _env_file=None,
        llm_enabled=enabled,
        llm_api_base="https://model.invalid/v1",
        llm_model_main="fixture-main",
        llm_model_extract="fixture-extract",
        var_dir=tmp_path,
    )
    return StructuredClient(settings, http=httpx.Client(transport=httpx.MockTransport(respond))), calls


def test_literal_field_bound_to_original_source_and_confidence(tmp_path: Path) -> None:
    client, calls = _client(tmp_path, [_proposal()])
    block = _block(confidence=0.72)
    result = extract_missing_fields(_document(), [block], [], client=client)
    assert len(result.fields) == 1 and not result.warnings
    field = result.fields[0]
    assert field.value == Decimal("500000.00") and field.extractor == "llm"
    assert field.confidence == 0.72 and field.evidence.page == 2
    assert field.evidence.bbox == block.bbox and field.evidence.text == block.text
    assert calls[0]["model"] == "fixture-extract"
    sent = json.loads(calls[0]["messages"][1]["content"][0]["text"])
    assert all(not field["field_key"].startswith("seals.") for field in sent["allowed_fields"])


@pytest.mark.parametrize(
    "proposal",
    [
        _proposal(field_key="invented_field"),
        _proposal(field_key="seals.borrower_seal", value="是"),
        _proposal(block_id="other-doc:p2:1"),
        _proposal(value="人民币陆拾万元整"),
        _proposal(value="500000.00"),  # Calculated/rewritten text is not a copied source span.
        _proposal(field_key="contract_no", value="人民币伍拾万元整"),
    ],
)
def test_rejects_hallucinated_unallowed_or_wrong_evidence(tmp_path: Path, proposal: dict) -> None:
    client, _ = _client(tmp_path, [proposal])
    result = extract_missing_fields(_document(), [_block()], [], client=client)
    assert not result.fields and result.warnings


def test_duplicate_proposals_and_partial_number_are_rejected(tmp_path: Path) -> None:
    client, _ = _client(tmp_path / "duplicates", [_proposal(), _proposal()])
    assert not extract_missing_fields(_document(), [_block()], [], client=client).fields
    client, _ = _client(tmp_path / "prefix", [_proposal(value="500")])
    assert not extract_missing_fields(_document(), [_block("借款金额约定为500000.00元")], [], client=client).fields


@pytest.mark.parametrize(
    ("text", "proposal"),
    [
        ("借款金额约定为人民币伍拾万元整。", _proposal(value="伍拾")),
        ("借款金额约定为100,000.00元。", _proposal(value="100")),
        (
            "借款人统一社会信用代码为123456789012345678。",
            _proposal(field_key="borrower_name", value="123456789012345678"),
        ),
        ("借款金额为人民币伍拾万元整，借款金额为人民币陆拾万元整。", _proposal()),
    ],
)
def test_complete_value_and_field_role_are_verified(tmp_path: Path, text: str, proposal: dict) -> None:
    client, _ = _client(tmp_path, [proposal])
    assert not extract_missing_fields(_document(), [_block(text)], [], client=client).fields


def test_conflicting_source_blocks_cannot_be_cherry_picked(tmp_path: Path) -> None:
    client, _ = _client(tmp_path, [_proposal()])
    other = _block("借款金额约定为人民币陆拾万元整。").model_copy(update={"block_id": "fixture:doc:p2:2"})
    result = extract_missing_fields(_document(), [_block(), other], [], client=client)
    assert not result.fields and result.warnings


def test_rule_value_including_unknown_is_never_overridden(tmp_path: Path) -> None:
    client, calls = _client(tmp_path, [_proposal()])
    existing = [ExtractedField(doc_id="fixture:doc", field_key="amount", value=None, value_type="null", confidence=0)]
    result = extract_missing_fields(_document(), [_block()], existing, client=client)
    assert not result.fields and not calls and existing[0].value is None


def test_disabled_or_failed_model_keeps_unknown_fields(tmp_path: Path) -> None:
    disabled, calls = _client(tmp_path / "disabled", [_proposal()], enabled=False)
    result = extract_missing_fields(_document(), [_block()], [], client=disabled)
    assert not calls and not result.fields and result.warnings
    unavailable, calls = _client(tmp_path / "failed", [], status=401)
    result = extract_missing_fields(_document(), [_block()], [], client=unavailable)
    assert len(calls) == 1 and not result.fields
    assert "model.invalid" not in " ".join(result.warnings)
    assert extract_missing_fields(_document(), [_block()], []).fields == []


def test_model_cache_is_separate_and_revalidates_current_source(tmp_path: Path) -> None:
    client, calls = _client(tmp_path, [_proposal()])
    first = extract_missing_fields(_document(), [_block()], [], client=client)
    moved = _block().model_copy(update={"bbox": BBox(x0=30, y0=400, x1=400, y1=420)})
    second = extract_missing_fields(_document(), [moved], [], client=client)
    assert len(calls) == 1 and first.fields[0].value == second.fields[0].value
    assert second.fields[0].evidence.bbox == moved.bbox  # Rebind evidence even for cached model suggestions.
    changed = extract_missing_fields(_document(), [_block("借款金额约定为人民币陆拾万元整。")], [], client=client)
    assert len(calls) == 2 and not changed.fields
    client.settings.llm_model_extract = "fixture-extract-v2"
    extract_missing_fields(_document(), [_block()], [], client=client)
    assert len(calls) == 3


def test_bounded_context_and_ambiguous_identity_do_not_call_model(tmp_path: Path) -> None:
    client, calls = _client(tmp_path, [_proposal()])
    assert not extract_missing_fields(_document(), [_block(), _block()], [], client=client).fields
    blocks = [_block("借款金额为" + "1" * 200).model_copy(update={"block_id": str(i)}) for i in range(257)]
    result = extract_missing_fields(_document(), blocks, [], client=client)
    assert not calls and not result.fields and result.warnings


def test_real_pdf_loader_fallback_does_not_pollute_rule_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    case = tmp_path / "case"
    (case / "docs").mkdir(parents=True)
    (case / "case.json").write_text(json.dumps({"review_date": "2026-09-10"}))
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    canvas = Canvas(str(case / "docs" / "loan_contract-signed.pdf"), pagesize=(500, 700), invariant=1)
    canvas.setFont("STSong-Light", 12)
    canvas.drawString(30, 650, "借款合同")
    canvas.drawString(30, 610, "借款金额约定为人民币伍拾万元整。")
    canvas.save()
    baseline = load_case_bundle(case)
    doc = baseline.documents[0]
    block = next(block for block in baseline.blocks[doc.doc_id] if "借款金额" in block.text)
    client, calls = _client(tmp_path / "client", [_proposal(block_id=block.block_id)])
    augmented = load_case_bundle(case, llm_client=client)
    assert augmented.facts.signed_loan_contract().amount.value == Decimal("500000.00")
    assert augmented.facts.signed_loan_contract().amount.evidence.bbox == block.bbox
    assert load_case_bundle(case).facts.signed_loan_contract().amount.value is None
    assert len(calls) == 1
