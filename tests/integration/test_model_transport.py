import json
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from loanreview.config import Settings
from loanreview.llm.structured import ModelUnavailable, StructuredClient, call_structured
from loanreview.schemas import FindingStatus
from loanreview.semantic import run_semantic


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: int


def settings(tmp_path: Path, **kwargs):
    return Settings(
        _env_file=None,
        var_dir=tmp_path,
        llm_enabled=True,
        llm_api_base="http://127.0.0.1:9999/v1",
        llm_model_main="local-test",
        llm_api_key="test-only-secret",
        **kwargs,
    )


def reply(content):
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 12, "completion_tokens": 4}},
    )


def test_disabled_does_not_contact_transport(tmp_path):
    def forbidden(request):
        raise AssertionError("must not call network")

    client = StructuredClient(Settings(_env_file=None), http=httpx.Client(transport=httpx.MockTransport(forbidden)))
    with pytest.raises(ModelUnavailable, match="model_not_configured"):
        call_structured(client=client, schema=Answer, prompt="return JSON", data={})


def test_repair_cache_schema_and_endpoint_isolation(tmp_path):
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        assert request.headers["authorization"] == "Bearer test-only-secret"
        return reply("{answer: 4,}")

    client = StructuredClient(settings(tmp_path), http=httpx.Client(transport=httpx.MockTransport(handler)))
    result = call_structured(client=client, schema=Answer, prompt="return JSON", data={"a": 1})
    assert result.value.answer == 4 and result.usage.input_tokens == 12
    assert call_structured(client=client, schema=Answer, prompt="return JSON", data={"a": 1}).usage.cached
    call_structured(client=client, schema=Answer, prompt="changed prompt", data={"a": 1})
    client.settings.llm_model_main = "different-model"
    call_structured(client=client, schema=Answer, prompt="return JSON", data={"a": 1})
    assert len(calls) == 3
    assert all("test-only-secret" not in p.read_text() for p in tmp_path.rglob("*.json"))


def test_invalid_schema_retries_at_most_twice_and_sanitizes_errors(tmp_path):
    calls = []

    def handler(request):
        calls.append(request)
        return reply('{"answer":"secret-invalid-value"}')

    client = StructuredClient(settings(tmp_path), http=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(ModelUnavailable) as error:
        call_structured(client=client, schema=Answer, prompt="return JSON", data={})
    assert len(calls) == 3 and "secret-invalid-value" not in str(error.value)
    assert not list(tmp_path.rglob("*.json"))


@pytest.mark.parametrize("status", [401, 403, 404])
def test_authentication_errors_not_retried(tmp_path, status):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, text="private provider failure")

    client = StructuredClient(settings(tmp_path), http=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(ModelUnavailable, match=f"model_http_{status}"):
        call_structured(client=client, schema=Answer, prompt="return JSON", data={})
    assert len(calls) == 1


def test_remote_plain_http_is_refused(tmp_path):
    config = settings(tmp_path)
    config.llm_api_base = "http://example.com/v1"
    with pytest.raises(ModelUnavailable, match="requires_https"):
        call_structured(client=StructuredClient(config), schema=Answer, prompt="return JSON", data={})


@pytest.mark.parametrize(
    "confidence,ids,expected",
    [
        (0.96, ["field-0", "field-1", "field-2"], FindingStatus.PASS),
        (0.50, ["field-0", "field-1", "field-2"], FindingStatus.NEEDS_HUMAN),
        (0.99, ["field-0", "invented", "field-2"], FindingStatus.NEEDS_HUMAN),
    ],
)
def test_model_relations_are_evidence_and_confidence_gated(repository, tmp_path, confidence, ids, expected):
    facts = repository.facts("dev-001")
    facts.drawdown.purpose = facts.drawdown.purpose.model_copy(update={"value": "钢材用于经营周转"})

    def handler(request):
        return reply(
            json.dumps(
                {"relation": "compatible", "confidence": confidence, "reason": "材料用途关系相符", "evidence_ids": ids}
            )
        )

    client = StructuredClient(settings(tmp_path), http=httpx.Client(transport=httpx.MockTransport(handler)))
    result = run_semantic(facts, ["C-USE-001"], client=client)[0]
    assert result.status == expected
    assert result.evidence == run_semantic(facts, ["C-USE-001"])[0].evidence


def test_raw_low_confidence_never_calls_model(repository, tmp_path):
    facts = repository.facts("dev-001")
    facts.drawdown.purpose = facts.drawdown.purpose.model_copy(update={"value": "未知用途", "confidence": 0.2})

    def forbidden(request):
        raise AssertionError("low-confidence extraction must remain human")

    client = StructuredClient(settings(tmp_path), http=httpx.Client(transport=httpx.MockTransport(forbidden)))
    assert run_semantic(facts, ["C-USE-001"], client=client)[0].status == FindingStatus.NEEDS_HUMAN
