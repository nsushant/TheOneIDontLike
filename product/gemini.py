"""Small Gemini Developer API adapter for the consent-gated demo.

Uses the documented REST structured-output endpoint. No SDK or other model
provider is initialized, and no request is sent until a UI action calls it.
"""
from __future__ import annotations

import json
import os
import threading
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .model_usage import ModelUsage, cached_response, remember_response, response_key
from .planning_prompts import EXTRACT_RULES, VERIFY_RULES, compact_planning_prompt


DEFAULT_MODEL = "gemini-3.5-flash-lite"
FREE_TIER_MODEL_ALLOWLIST = {DEFAULT_MODEL, "gemini-3.1-flash-lite"}


class GeminiAPIError(RuntimeError):
    def __init__(self, status_code: int | None, reason: str):
        super().__init__(reason)
        self.status_code = status_code
        self.reason = reason


def configured_model() -> str:
    model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip()
    if model not in FREE_TIER_MODEL_ALLOWLIST:
        raise ValueError("This demo permits only gemini-3.5-flash-lite or gemini-3.1-flash-lite.")
    return model


def api_key_present() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY", "").strip())


def generate_json(*, system_prompt: str, user_prompt: str, schema: Mapping[str, Any],
                  model: str | None = None, max_output_tokens: int = 2200,
                  timeout_seconds: float = 35.0, ledger: ModelUsage | None = None,
                  stage: str = "intake") -> tuple[dict[str, Any], dict[str, int]]:
    """Make one bounded Gemini call and parse its structured JSON response."""
    return generate_json_parts(
        parts=[{"text": user_prompt}], system_prompt=system_prompt, schema=schema,
        model=model, max_output_tokens=max_output_tokens, timeout_seconds=timeout_seconds,
        ledger=ledger, stage=stage,
    )


def generate_json_parts(*, parts: list[dict[str, Any]], schema: Mapping[str, Any],
                        system_prompt: str = "", model: str | None = None,
                        max_output_tokens: int = 2200,
                        timeout_seconds: float = 35.0, ledger: ModelUsage | None = None,
                        stage: str = "media") -> tuple[dict[str, Any], dict[str, int]]:
    model_name = model or configured_model()
    if model_name not in FREE_TIER_MODEL_ALLOWLIST:
        raise ValueError("Only the configured free-tier Gemini demo model is allowed.")
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise GeminiAPIError(None, "missing_key")
    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "candidateCount": 1,
            "maxOutputTokens": max_output_tokens,
            "responseMimeType": "application/json",
            "responseJsonSchema": dict(schema),
        },
    }
    if system_prompt:
        payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    if ledger is not None:
        cache_key = response_key(model_name, key, encoded)
        cached = cached_response(cache_key)
        if cached is not None:
            ledger.record(stage, cache_hit=True)
            return json.loads(cached), {"input_tokens": 0, "output_tokens": 0}
        if not ledger.reserve(stage, max_output_tokens):
            raise GeminiAPIError(None, "budget_exhausted")
    request = Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent",
        data=encoded,
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urlopen(request, timeout=max(1.0, min(timeout_seconds, 35.0))) as response:
            body = json.load(response)
    except HTTPError as exc:
        error = GeminiAPIError(exc.code, "api_error")
        if ledger is not None:
            ledger.fail(error)
        raise error from exc
    except (URLError, TimeoutError) as exc:
        error = GeminiAPIError(None, "connection_error")
        if ledger is not None:
            ledger.fail(error)
        raise error from exc
    candidates = body.get("candidates") or []
    metadata = body.get("usageMetadata") or {}
    usage = {
        "input_tokens": int(metadata.get("promptTokenCount") or 0),
        "output_tokens": int(metadata.get("candidatesTokenCount") or 0)
                         + int(metadata.get("thoughtsTokenCount") or 0),
    }
    if ledger is not None:
        ledger.record(stage, **usage)
    response_parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
    output = "".join(str(part.get("text", "")) for part in response_parts
                     if isinstance(part, dict) and not part.get("thought"))
    if not output:
        raise GeminiAPIError(None, "empty_response")
    try:
        parsed = json.loads(output)
    except json.JSONDecodeError as exc:
        raise GeminiAPIError(None, "invalid_json") from exc
    if not isinstance(parsed, dict):
        raise GeminiAPIError(None, "non_object_response")
    if ledger is not None and candidates[0].get("finishReason", "STOP") == "STOP":
        remember_response(cache_key, output)
    return parsed, usage


class GeminiMediaClient:
    """The small Responses-shaped surface expected by the existing media layer."""

    def __init__(self, model: str, timeout_seconds: float = 35.0, ledger: ModelUsage | None = None):
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.responses = self
        self.ledger = ledger

    def with_options(self, *, timeout: float) -> "GeminiMediaClient":
        return GeminiMediaClient(self.model, timeout_seconds=timeout, ledger=self.ledger)

    def create(self, *, model: str, input: list[dict[str, Any]],
               max_output_tokens: int, text: Mapping[str, Any]) -> Any:
        if model != self.model:
            raise ValueError("Media inspection model must match the configured Gemini model.")
        content = input[0]["content"]
        parts = []
        for item in content:
            if item.get("type") == "input_text":
                parts.append({"text": item["text"]})
            elif item.get("type") == "input_image":
                data_url = item["image_url"]
                prefix, encoded = data_url.split(",", 1)
                mime_type = prefix.removeprefix("data:").split(";", 1)[0]
                parts.append({"inlineData": {"mimeType": mime_type, "data": encoded}})
        parsed, usage = generate_json_parts(
            parts=parts, schema=text["format"]["schema"], model=model,
            max_output_tokens=max_output_tokens, timeout_seconds=self.timeout_seconds,
            ledger=self.ledger,
        )
        return SimpleNamespace(
            output_text=json.dumps(parsed),
            usage=SimpleNamespace(input_tokens=usage["input_tokens"], output_tokens=usage["output_tokens"]),
        )


def schema_for_prompt(system_prompt: str) -> Mapping[str, Any]:
    from campaign_engine import spec_extraction, strategy_translation
    if system_prompt == spec_extraction.EXTRACTOR_SYSTEM_PROMPT:
        return spec_extraction.EXTRACTION_JSON_SCHEMA
    if system_prompt == spec_extraction.VERIFIER_SYSTEM_PROMPT:
        return spec_extraction.VERIFICATION_JSON_SCHEMA
    if system_prompt == strategy_translation.TRANSLATOR_SYSTEM_PROMPT:
        return strategy_translation.CONFIG_JSON_SCHEMA
    if system_prompt == strategy_translation.VERIFIER_SYSTEM_PROMPT:
        return strategy_translation.VERIFICATION_JSON_SCHEMA
    raise ValueError("Gemini adapter received an unrecognized system prompt")


class GeminiJsonModel:
    """Implements the campaign engine's JsonModel contract and usage accounting."""

    def __init__(self, model: str | None = None, *, ledger: ModelUsage | None = None,
                 stage: str = "extractor"):
        self.model = model or configured_model()
        if self.model not in FREE_TIER_MODEL_ALLOWLIST:
            raise ValueError("This demo only supports the free-tier Gemini model.")
        self.usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}
        self.client = GeminiMediaClient(self.model, ledger=ledger)
        self.ledger = ledger
        self.stage = stage
        self._lock = threading.Lock()
        self._thread = threading.local()

    def set_request_timeout_seconds(self, seconds: float) -> None:
        self._thread.timeout_seconds = seconds

    def generate_json(self, *, system_prompt: str, user_prompt: str) -> Mapping[str, Any]:
        from campaign_engine import spec_extraction

        schema = schema_for_prompt(system_prompt)
        output_cap = 2200
        if system_prompt == spec_extraction.EXTRACTOR_SYSTEM_PROMPT:
            system_prompt = EXTRACT_RULES
            user_prompt = compact_planning_prompt(user_prompt, verification=False)
        elif system_prompt == spec_extraction.VERIFIER_SYSTEM_PROMPT:
            output_cap = 768
            system_prompt = VERIFY_RULES
            user_prompt = compact_planning_prompt(user_prompt, verification=True)
        parsed, usage = generate_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=schema, model=self.model, max_output_tokens=output_cap,
            timeout_seconds=getattr(self._thread, "timeout_seconds", 35.0),
            ledger=self.ledger, stage=self.stage,
        )
        with self._lock:
            self.usage["calls"] += 1
            self.usage["input_tokens"] += usage["input_tokens"]
            self.usage["output_tokens"] += usage["output_tokens"]
        return parsed
