"""Real structured HTTP adapter rejects unmeasurable attempts without hiding known costs."""

import json

import httpx
import pytest
from pydantic import BaseModel

from loanreview.config import Settings
from loanreview.llm.structured import ModelUnavailable, StructuredClient


class Answer(BaseModel):
    value: int


def client_for(tmp_path, responses):
    requests, usages = [], []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json=responses[min(len(requests) - 1, len(responses) - 1)])

    client = StructuredClient(Settings(_env_file=None, llm_enabled=True, llm_api_base="https://offline.invalid/v1",
                                      llm_model_main="explicit-fixture", var_dir=tmp_path),
                              http=httpx.Client(transport=httpx.MockTransport(respond)), usage_sink=usages.append)
    return client, requests, usages


def response(value, usage):
    result = {"choices": [{"message": {"content": json.dumps(value)}}]}
    if usage is not None:
        result["usage"] = usage
    return result


@pytest.mark.parametrize("usage", [None, {"prompt_tokens": -1, "completion_tokens": 5},
                                   {"prompt_tokens": True, "completion_tokens": 5},
                                   {"prompt_tokens": "20", "completion_tokens": 5},
                                   {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 99}])
def test_unverifiable_provider_usage_is_never_retried_or_cached(tmp_path, usage):
    client, requests, usages = client_for(tmp_path, [response({"value": 1}, usage)])
    with pytest.raises(ModelUnavailable):
        client.call(schema=Answer, prompt="synthetic", data={})
    assert len(requests) == 1 and not usages[-1].verified
    assert not list(tmp_path.rglob("*.json"))


def test_bad_second_attempt_preserves_first_known_cost_and_marks_total_unknown(tmp_path):
    client, requests, usages = client_for(tmp_path, [
        response({"wrong_schema": 1}, {"prompt_tokens": 20, "completion_tokens": 5}),
        response({"value": 2}, None),
    ])
    with pytest.raises(ModelUnavailable):
        client.call(schema=Answer, prompt="synthetic", data={})
    assert len(requests) == 2
    assert (usages[-1].input_tokens, usages[-1].output_tokens) == (20, 5)
    assert not usages[-1].verified
