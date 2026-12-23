"""Explicit process settings, synthetic endpoints and MockTransport only."""

import json
import subprocess
from decimal import Decimal

import httpx
import pytest
from PIL import Image
from pydantic import BaseModel

from loanreview.config import Settings as ServiceSettings
from loanreview.harness.mcp_proc import McpProcess
from loanreview.harness.roles import REPO
from loanreview.harness.settings import Settings
from loanreview.harness.tool_models import effective_service_settings, service_overrides
from loanreview.llm.structured import ModelUnavailable, StructuredClient
from loanreview.mcp_server.__main__ import runtime_settings
from loanreview.parsing.vlm import VLMOCR


def aliases():
    return {
        name: {"provider": "OpenAI", "api_base": f"https://{name}.invalid/v1",
               "api_key": f"synthetic-{name}-secret", "model": f"explicit-{name}"}
        for name in ("main", "reader", "judge", "vlm")
    }


def test_explicit_visual_timeout_reaches_the_mcp_child_without_loading_host_env(tmp_path):
    from evals.report import provenance

    runtime = Settings(
        _env_file=None, **{f"LR_MODEL_{k.upper()}": v for k, v in aliases().items()},
        LR_TOOL_MODELS_ENABLED=True, OCR_BACKEND="vlm", LLM_TIMEOUT_SECONDS=115,
    )
    config = ServiceSettings(_env_file=None, **service_overrides(runtime))
    child = McpProcess(tmp_path, allowed_roots=[REPO], llm_enabled=True, service_settings=config)
    assert float(child._environment()["LLM_TIMEOUT_SECONDS"]) == 115
    metadata = provenance(runtime)
    assert metadata["run_configuration"]["tool_timeout_s"] == 115
    assert "synthetic-vlm-secret" not in json.dumps(metadata)


def service(tmp_path, *, enabled=False):
    values = aliases()
    runtime = Settings(_env_file=None, **{f"LR_MODEL_{name.upper()}": value for name, value in values.items()},
                       LR_TOOL_MODELS_ENABLED=enabled, OCR_BACKEND="vlm", SWARM_TOKEN_BUDGET=12345)
    config = effective_service_settings(ServiceSettings(
        _env_file=None, **service_overrides(runtime), var_dir=tmp_path / "ignored-home",
        lr_allowed_roots="/", db_url="sqlite:///ignored.db", mcp_token="not-forwarded",
        entrusted_payment_threshold=Decimal("500000.00"), llm_cache=False,
    ))
    return config


@pytest.mark.parametrize("enabled", [False, True])
def test_explicit_config_reaches_real_child_without_dotenv_or_root_override(tmp_path, monkeypatch, enabled):
    config = service(tmp_path, enabled=enabled)
    monkeypatch.setenv("LR_MODEL_JUDGE__MODEL", "ambient-wrong-model")
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LR_ALLOWED_ROOTS", "/")
    monkeypatch.setenv("ENTRUSTED_PAYMENT_THRESHOLD", "1")
    process = McpProcess(tmp_path / "owned", allowed_roots=[REPO / "data/v2/dev"],
                         service_settings=config, llm_enabled=enabled)
    child_env = process._environment()
    # A separately located dotenv must not fill explicit empty values.
    (tmp_path / ".env").write_text("LLM_MODEL_MAIN=dotenv-wrong\nLR_ALLOWED_ROOTS=/\n")
    code = '''
import json
from loanreview.mcp_server.__main__ import runtime_settings
s=runtime_settings()
print(json.dumps({"enabled":s.llm_enabled,"judge":s.llm_model_main,"vlm":s.lr_model_vlm.model,
 "threshold":str(s.entrusted_payment_threshold),"budget":s.swarm_token_budget,"ocr":s.ocr_backend,
 "home":str(s.var_dir),"roots":s.lr_allowed_roots,"db":s.db_url,
 "secret_matches":s.llm_api_key.get_secret_value()=="synthetic-judge-secret"}))
'''
    result = subprocess.run([str(process.python), "-c", code], cwd=tmp_path, env=child_env,
                            capture_output=True, text=True, check=True, timeout=30)
    value = json.loads(result.stdout)
    assert value == {"enabled": enabled, "judge": "explicit-judge", "vlm": "explicit-vlm",
                     "threshold": "500000.00", "budget": 12345, "ocr": "vlm",
                     "home": str(process.lr_home), "roots": str((REPO / "data/v2/dev").resolve()),
                     "db": f"sqlite:///{process.database}", "secret_matches": True}
    assert "synthetic-judge-secret" not in result.stdout + result.stderr
    assert "not-forwarded" not in child_env.values()


def test_enable_requires_both_explicit_flag_and_enabled_service_config(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")
    assert McpProcess(tmp_path / "default", allowed_roots=[REPO])._environment()["LLM_ENABLED"] == "false"
    for config in (None, service(tmp_path, enabled=False)):
        with pytest.raises(ValueError, match="显式"):
            McpProcess(tmp_path / "x", allowed_roots=[REPO], service_settings=config, llm_enabled=True)
    config = service(tmp_path, enabled=True)
    assert McpProcess(tmp_path / "off", allowed_roots=[REPO], service_settings=config)._environment()[
        "LLM_ENABLED"] == "false"


def test_null_alias_and_empty_model_do_not_inherit_ambient_settings(tmp_path, monkeypatch):
    config = ServiceSettings(_env_file=None, lr_model_judge=None, lr_model_vlm=None,
                             llm_api_key="", llm_api_base="", llm_model_main="", llm_enabled=False)
    process = McpProcess(tmp_path / "lr", allowed_roots=[REPO], service_settings=config)
    monkeypatch.setenv("LR_MODEL_JUDGE__MODEL", "ambient")
    monkeypatch.setenv("LLM_MODEL_MAIN", "ambient")
    env = process._environment()
    monkeypatch.setattr("os.environ", env)
    child = runtime_settings()
    assert child.lr_model_judge is None and child.lr_model_vlm is None
    assert child.llm_model_main == "" and not child.llm_enabled


def test_child_profile_drives_mock_judge_and_vlm_payloads_and_usage(tmp_path, monkeypatch):
    config = service(tmp_path, enabled=True)
    process = McpProcess(tmp_path / "lr", allowed_roots=[REPO], service_settings=config, llm_enabled=True)
    monkeypatch.setattr("os.environ", process._environment())
    child = runtime_settings()
    usage, requests = [], []
    class Answer(BaseModel):
        ok: bool
    def respond(request):
        payload = json.loads(request.content)
        requests.append((request, payload))
        if payload["model"] == "explicit-vlm":
            value = {"page": 1, "coordinate_system": "normalized_top_left", "lines": [
                {"text": "合成凭证", "confidence": 0.9, "bbox": {"x0": 0.1, "y0": 0.1, "x1": 0.5, "y1": 0.2}}]}
        else:
            value = {"ok": True}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(value)}}],
                                         "usage": {"prompt_tokens": 4, "completion_tokens": 2}})
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        result = StructuredClient(child, http=http, usage_sink=usage.append).call(
            schema=Answer, prompt="synthetic", data={})
        image = tmp_path / "synthetic.png"
        Image.new("RGB", (200, 200), "white").save(image)
        lines = VLMOCR(child, http=http, usage_sink=usage.append).recognize(image, "doc", 1, (200, 200))
        assert result.value.ok and lines[0].text == "合成凭证"
        assert len(requests) == 2 and [(u.input_tokens, u.output_tokens) for u in usage] == [(4, 2), (4, 2)]
        assert requests[0][1]["model"] == "explicit-judge" and requests[1][1]["model"] == "explicit-vlm"
        assert requests[0][0].headers["authorization"] == "Bearer synthetic-judge-secret"
        assert requests[1][0].headers["authorization"] == "Bearer synthetic-vlm-secret"
        assert requests[1][1]["messages"][1]["content"][1]["type"] == "image_url"
        with pytest.raises(ModelUnavailable):
            StructuredClient(child.model_copy(update={"llm_enabled": False}), http=http).call(
                schema=Answer, prompt="synthetic", data={})
        assert len(requests) == 2
