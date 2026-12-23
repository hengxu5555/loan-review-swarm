"""VLM adapter contract over a real StructuredClient with local MockTransport only."""

import base64
import json

import httpx
import pytest
from PIL import Image

from loanreview.config import ModelEndpoint, Settings
from loanreview.parsing.ocr import OCRUnavailable
from loanreview.parsing.vlm import PROMPT_VERSION, VLMOCR


@pytest.fixture
def sample(tmp_path):
    image = tmp_path / "page.png"
    Image.new("RGB", (120, 160), "white").save(image)
    settings = Settings(
        _env_file=None,
        var_dir=tmp_path / "var",
        ocr_backend="vlm",
        llm_enabled=True,
        lr_model_vlm=ModelEndpoint(
            provider="OpenAI",
            api_base="https://mock.invalid/v1",
            api_key="synthetic-test-credential",
            model="mock-vision",
        ),
    )
    page = {
        "page": 2,
        "coordinate_system": "normalized_top_left",
        "lines": [{"text": "合成测试原文", "confidence": 0.81, "bbox": {"x0": 0.1, "y0": 0.2, "x1": 0.8, "y1": 0.3}}],
    }
    return image, settings, page


def client_for(page, requests, *, usage=True):
    def handle(request):
        requests.append(request)
        body = {"choices": [{"message": {"content": json.dumps(page)}}]}
        if usage:
            body["usage"] = {"prompt_tokens": 30, "completion_tokens": 12}
        return httpx.Response(200, json=body)

    return httpx.Client(transport=httpx.MockTransport(handle))


def test_visual_payload_scaled_evidence_cache_and_usage(sample):
    """TL-R2.1 RT-R2.2: actual image/schema request, page evidence scaling and visible usage accounting."""
    image, settings, page = sample
    requests, usage, checkpoints = [], [], []
    with client_for(page, requests) as http:
        adapter = VLMOCR(settings, http=http, usage_sink=usage.append, before_request=lambda: checkpoints.append(True))
        blocks = adapter.recognize(image, "D01", 2, (600, 800))
        assert blocks[0].text == "合成测试原文" and blocks[0].confidence == 0.81
        assert blocks[0].bbox.model_dump() == {"x0": 60.0, "y0": 160.0, "x1": 480.0, "y1": 240.0}
        assert blocks[0].doc_id == "D01" and blocks[0].page == 2
        body = json.loads(requests[0].content)
        assert body["model"] == "mock-vision" and body["response_format"]["type"] == "json_schema"
        content = body["messages"][1]["content"]
        assert (
            content[1]["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(image.read_bytes()).decode()
        )
        assert PROMPT_VERSION in body["messages"][0]["content"]
        assert "synthetic-test-credential" not in requests[0].content.decode()
        assert (usage[0].input_tokens, usage[0].output_tokens) == (30, 12)
        assert adapter.recognize(image, "D01", 2, (600, 800)) == blocks
        assert len(requests) == 1 and usage[-1].cached is True
        assert len(checkpoints) == 2
        altered = settings.model_copy(
            update={"lr_model_vlm": settings.lr_model_vlm.model_copy(update={"provider": "Other"})}
        )
        another = VLMOCR(altered, http=http)
        assert another.fingerprint != adapter.fingerprint
        another.recognize(image, "D01", 2, (600, 800))
        assert len(requests) == 2


@pytest.mark.parametrize("mutation", ["disabled", "backend", "alias", "credential"])
def test_no_request_without_complete_explicit_opt_in(sample, mutation):
    """RT-R2.1: no automatic remote fallback when backend, enablement or VLM alias is missing."""
    image, settings, page = sample
    if mutation == "disabled":
        settings.llm_enabled = False
    elif mutation == "backend":
        settings.ocr_backend = "tesseract"
    elif mutation == "alias":
        settings.lr_model_vlm = None
    else:
        settings.lr_model_vlm = settings.lr_model_vlm.model_copy(update={"api_key": settings.llm_api_key})
    requests = []
    with client_for(page, requests) as http, pytest.raises(OCRUnavailable, match="显式"):
        VLMOCR(settings, http=http).recognize(image, "D01", 2, (600, 800))
    assert not requests


@pytest.mark.parametrize("mutation", ["page", "bounds", "area", "confidence", "coercion", "extra"])
def test_bad_model_coordinates_and_identity_are_rejected_with_usage(sample, mutation):
    """TL-R2.1: no evidence may escape requested page or strict bounded OCR schema."""
    image, settings, page = sample
    if mutation == "page":
        page["page"] = 3
    elif mutation == "bounds":
        page["lines"][0]["bbox"]["x1"] = 1.2
    elif mutation == "area":
        page["lines"][0]["bbox"]["x1"] = 0.05
    elif mutation == "confidence":
        page["lines"][0]["confidence"] = 1.1
    elif mutation == "coercion":
        page["page"] = "2"
    else:
        page["approved"] = True
    requests, usage = [], []
    with client_for(page, requests) as http, pytest.raises(OCRUnavailable):
        VLMOCR(settings, http=http, usage_sink=usage.append).recognize(image, "D01", 2, (600, 800))
    assert 1 <= len(requests) <= 3
    assert usage[-1].input_tokens == 30 * len(requests) and usage[-1].output_tokens == 12 * len(requests)


def test_missing_usage_fails_without_claiming_zero_cost(sample):
    """RT-R2.2: missing provider usage is unavailable, not a successful zero-cost OCR result."""
    image, settings, page = sample
    requests, usage = [], []
    with client_for(page, requests, usage=False) as http, pytest.raises(OCRUnavailable):
        VLMOCR(settings, http=http, usage_sink=usage.append).recognize(image, "D01", 2, (600, 800))
    assert len(requests) == 1 and usage[-1].attempts == 1
