"""Small Gemini client. Every call is optional: claims still finish without it."""

import base64
import json
import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings
from app.db import transaction

logger = logging.getLogger(__name__)

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:{method}"
BUSY_CODES = (429, 500, 503)


class ModelUnavailableError(Exception):
    """The model could not answer. Callers fall back to plain rules."""


@dataclass(frozen=True)
class Image:
    content: bytes
    mime_type: str = "image/jpeg"


def is_enabled() -> bool:
    return bool(get_settings().gemini_api_key.get_secret_value())


def ask(
    purpose: str,
    system: str,
    prompt: str,
    *,
    schema: dict[str, Any] | None = None,
    images: tuple[Image, ...] = (),
    claim_id: str | None = None,
    timeout: float = 40,
    waits: tuple[float, ...] = (2, 4),
) -> Any:
    """Return parsed JSON when a schema is given, otherwise text.

    `waits` holds the seconds to wait before each repeat when the model is busy.
    """
    body = _request_body(system, prompt, schema, images)
    started = time.monotonic()
    usage: dict[str, int] = {}
    succeeded = False
    try:
        data = _post(body, timeout, waits)
        usage = data.get("usageMetadata", {})
        text = _text_of(data)
        result = json.loads(text) if schema else text.strip()
        succeeded = True
        return result
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as error:
        logger.warning("Model call for %s failed: %s", purpose, type(error).__name__)
        raise ModelUnavailableError(type(error).__name__) from error
    finally:
        _save_call(purpose, claim_id, usage, started, succeeded)


def ask_stream(
    purpose: str,
    system: str,
    prompt: str,
    *,
    schema: dict[str, Any],
    claim_id: str | None = None,
    timeout: float = 40,
    waits: tuple[float, ...] = (2, 4),
) -> Iterator[str]:
    """Yield the answer's JSON text while the model is still writing it."""
    body = _request_body(system, prompt, schema)
    started = time.monotonic()
    usage: dict[str, int] = {}
    succeeded = False
    try:
        for wait in (*waits, None):
            with httpx.stream(
                "POST",
                _url("streamGenerateContent"),
                json=body,
                params={"alt": "sse"},
                headers=_headers(),
                timeout=timeout,
            ) as reply:
                if reply.status_code in BUSY_CODES and wait is not None:
                    time.sleep(wait)
                    continue
                reply.raise_for_status()
                for line in reply.iter_lines():
                    if line.startswith("data:"):
                        data = json.loads(line[5:])
                        usage = data.get("usageMetadata", usage)
                        if text := _text_of(data):
                            yield text
            break
        succeeded = True
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as error:
        logger.warning("Model call for %s failed: %s", purpose, type(error).__name__)
        raise ModelUnavailableError(type(error).__name__) from error
    finally:
        _save_call(purpose, claim_id, usage, started, succeeded)


def _request_body(
    system: str,
    prompt: str,
    schema: dict[str, Any] | None,
    images: tuple[Image, ...] = (),
) -> dict[str, Any]:
    if not is_enabled():
        raise ModelUnavailableError("No API key")
    parts: list[dict[str, Any]] = [
        {"inline_data": {"mime_type": i.mime_type, "data": base64.b64encode(i.content).decode()}}
        for i in images
    ]
    config: dict[str, Any] = {"temperature": 0, "maxOutputTokens": 4096}
    if schema:
        config |= {"responseMimeType": "application/json", "responseSchema": schema}
    return {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [*parts, {"text": prompt}]}],
        "generationConfig": config,
    }


def _text_of(data: dict[str, Any]) -> str:
    content = data["candidates"][0].get("content", {})
    parts = content.get("parts", [])
    return "".join(part.get("text", "") for part in parts if not part.get("thought"))


def _save_call(
    purpose: str, claim_id: str | None, usage: dict[str, int], started: float, succeeded: bool
) -> None:
    output = usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0)
    with transaction() as db:
        db.execute(
            "insert into llm_calls (claim_id, purpose, model, input_tokens, output_tokens,"
            " duration_ms, succeeded) values (%s, %s, %s, %s, %s, %s, %s)",
            (
                claim_id,
                purpose,
                get_settings().gemini_model,
                usage.get("promptTokenCount", 0),
                output,
                int((time.monotonic() - started) * 1000),
                succeeded,
            ),
        )


def _url(method: str) -> str:
    return URL.format(model=get_settings().gemini_model, method=method)


def _headers() -> dict[str, str]:
    return {"x-goog-api-key": get_settings().gemini_api_key.get_secret_value()}


def _post(body: dict[str, Any], timeout: float, waits: tuple[float, ...]) -> dict[str, Any]:
    for wait in (*waits, None):
        response = httpx.post(
            _url("generateContent"), json=body, headers=_headers(), timeout=timeout
        )
        if response.status_code not in BUSY_CODES or wait is None:
            break
        time.sleep(wait)
    response.raise_for_status()
    return response.json()
