"""Bounded OpenAI-compatible structured calls with validated output and content cache.

The transport accepts injected httpx clients for local integration tests. No SDK
global configuration, model output, credentials or document text is logged.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Generic, TypeVar
from urllib.parse import urlsplit

import httpx
from json_repair import repair_json
from pydantic import BaseModel, ValidationError

from loanreview.config import Settings

T = TypeVar("T", bound=BaseModel)


class ModelUnavailable(RuntimeError):
    """Safe error code for downstream conservative fallback."""


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cached: bool = False
    attempts: int = 0
    verified: bool = True


@dataclass(frozen=True)
class StructuredResult(Generic[T]):
    value: T
    usage: Usage
    model: str


def configured(settings: Settings) -> bool:
    return bool(settings.llm_enabled and settings.llm_api_base and settings.llm_model_main)


class StructuredClient:
    def __init__(
        self,
        settings: Settings,
        *,
        http: httpx.Client | None = None,
        usage_sink: Callable[[Usage], None] | None = None,
    ) -> None:
        self.settings = settings
        self.http = http
        self.usage_sink = usage_sink
        self._lock = threading.RLock()

    def call(
        self, *, schema: type[T], prompt: str, data: Any, images: tuple[Path, ...] = (), model: str | None = None
    ) -> StructuredResult[T]:
        if not configured(self.settings):
            raise ModelUnavailable("model_not_configured")
        base = self.settings.llm_api_base.rstrip("/")
        parsed = urlsplit(base)
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ModelUnavailable("invalid_model_endpoint")
        if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ModelUnavailable("remote_model_requires_https")
        selected = model or self.settings.llm_model_main
        if len(images) > 4 or sum(p.stat().st_size for p in images) > 40_000_000:
            raise ModelUnavailable("model_image_limit_exceeded")
        content: list[dict[str, Any]] = [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]
        for image in images:
            if image.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"} or image.stat().st_size > 20_000_000:
                raise ModelUnavailable("invalid_model_image")
            mime = "jpeg" if image.suffix.lower() in {".jpg", ".jpeg"} else image.suffix.lower()[1:]
            encoded = base64.b64encode(image.read_bytes()).decode("ascii")
            content.append({"type": "image_url", "image_url": {"url": f"data:image/{mime};base64,{encoded}"}})
        response_format: dict[str, Any] = {"type": self.settings.llm_response_format}
        if self.settings.llm_response_format == "json_schema":
            response_format["json_schema"] = {"name": schema.__name__, "schema": schema.model_json_schema()}
        payload = {
            "model": selected,
            "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": content}],
            "temperature": 0,
            "max_tokens": 4096,
            "response_format": response_format,
        }
        key = hashlib.sha256(
            json.dumps(
                {"endpoint": base, "body": payload, "schema": schema.model_json_schema(), "version": 1},
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        cache = self.settings.var_dir / "model_cache" / f"{key}.json"
        with self._lock:
            if self.settings.llm_cache and cache.is_file():
                try:
                    value = schema.model_validate_json(cache.read_text(encoding="utf-8"))
                    usage = Usage(cached=True)
                    if self.usage_sink:
                        self.usage_sink(usage)
                    return StructuredResult(value, usage, selected)
                except (OSError, ValidationError):
                    pass
            headers = {"Content-Type": "application/json"}
            secret = self.settings.llm_api_key.get_secret_value()
            if secret:
                headers["Authorization"] = "Bearer " + secret
            total_in = total_out = 0
            attempts = 0
            usage_verified = True
            call_usage_valid = False
            client = self.http or httpx.Client(timeout=self.settings.llm_timeout_seconds, follow_redirects=False)
            try:
                for attempt in range(3):
                    attempts = attempt + 1
                    call_usage_valid = False
                    try:
                        with client.stream(
                            "POST", base + "/chat/completions", json=payload, headers=headers
                        ) as response:
                            if response.status_code in {401, 403, 404}:
                                raise ModelUnavailable(f"model_http_{response.status_code}")
                            response.raise_for_status()
                            chunks = bytearray()
                            for chunk in response.iter_bytes():
                                chunks.extend(chunk)
                                if len(chunks) > 2_000_000:
                                    raise ModelUnavailable("model_response_too_large")
                        body = json.loads(chunks)
                        usage_data = body.get("usage", {})
                        if (not isinstance(usage_data, dict)
                                or not {"prompt_tokens", "completion_tokens"} <= usage_data.keys()):
                            usage_verified = False
                            raise ModelUnavailable("model_usage_missing")
                        incoming, outgoing = usage_data["prompt_tokens"], usage_data["completion_tokens"]
                        if (type(incoming) is not int or type(outgoing) is not int or incoming < 0 or outgoing < 0
                                or incoming + outgoing <= 0
                                or ("total_tokens" in usage_data
                                    and usage_data["total_tokens"] != incoming + outgoing)):
                            usage_verified = False
                            raise ModelUnavailable("model_usage_invalid")
                        total_in += incoming
                        total_out += outgoing
                        call_usage_valid = True
                        raw = body["choices"][0]["message"]["content"]
                        if not isinstance(raw, str):
                            raise ValueError("non_text_response")
                        repaired = repair_json(raw, return_objects=True)
                        value = schema.model_validate(repaired)
                        usage = Usage(total_in, total_out, attempts=attempt + 1)
                        if self.settings.llm_cache:
                            cache.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                            temporary = cache.with_suffix(f".{uuid.uuid4().hex}.tmp")
                            temporary.write_text(value.model_dump_json(), encoding="utf-8")
                            temporary.chmod(0o600)
                            temporary.replace(cache)
                        return StructuredResult(value, usage, selected)
                    except httpx.HTTPError:
                        # A failed transport does not establish whether the provider
                        # consumed tokens. Do not hide an unknown cost in retries.
                        usage_verified = False
                        raise ModelUnavailable("model_transport_usage_unknown") from None
                    except (ValueError, KeyError, IndexError, TypeError):
                        if not call_usage_valid:
                            usage_verified = False
                            raise ModelUnavailable("model_response_usage_unknown") from None
                        if attempt == 2:
                            raise ModelUnavailable("model_response_invalid_or_unavailable") from None
                raise ModelUnavailable("model_response_unavailable")
            finally:
                if self.http is None:
                    client.close()
                if self.usage_sink:
                    self.usage_sink(Usage(total_in, total_out, attempts=attempts,
                                          verified=usage_verified and call_usage_valid))


def call_structured(
    *,
    client: StructuredClient,
    schema: type[T],
    prompt: str,
    data: Any,
    images: tuple[Path, ...] = (),
    model: str | None = None,
) -> StructuredResult[T]:
    return client.call(schema=schema, prompt=prompt, data=data, images=images, model=model)
