"""Small Gemini client. Every call is optional: claims still finish without it."""

import base64
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings
from app.db import transaction

logger = logging.getLogger(__name__)

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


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
    if not is_enabled():
        raise ModelUnavailableError("No API key")
    settings = get_settings()
    parts: list[dict[str, Any]] = [
        {"inline_data": {"mime_type": i.mime_type, "data": base64.b64encode(i.content).decode()}}
        for i in images
    ]
    config: dict[str, Any] = {"temperature": 0, "maxOutputTokens": 4096}
    if schema:
        config |= {"responseMimeType": "application/json", "responseSchema": schema}
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [*parts, {"text": prompt}]}],
        "generationConfig": config,
    }
    started = time.monotonic()
    usage: dict[str, int] = {}
    succeeded = False
    try:
        data = _post(body, timeout, waits)
        usage = data.get("usageMetadata", {})
        answer = data["candidates"][0]["content"]["parts"]
        text = "".join(part.get("text", "") for part in answer if not part.get("thought"))
        result = json.loads(text) if schema else text.strip()
        succeeded = True
        return result
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as error:
        logger.warning("Model call for %s failed: %s", purpose, type(error).__name__)
        raise ModelUnavailableError(type(error).__name__) from error
    finally:
        output = usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0)
        with transaction() as db:
            db.execute(
                "insert into llm_calls (claim_id, purpose, model, input_tokens, output_tokens,"
                " duration_ms, succeeded) values (%s, %s, %s, %s, %s, %s, %s)",
                (
                    claim_id,
                    purpose,
                    settings.gemini_model,
                    usage.get("promptTokenCount", 0),
                    output,
                    int((time.monotonic() - started) * 1000),
                    succeeded,
                ),
            )


def _post(body: dict[str, Any], timeout: float, waits: tuple[float, ...]) -> dict[str, Any]:
    settings = get_settings()
    headers = {"x-goog-api-key": settings.gemini_api_key.get_secret_value()}
    url = URL.format(model=settings.gemini_model)
    for wait in (*waits, None):
        response = httpx.post(url, json=body, headers=headers, timeout=timeout)
        if response.status_code not in (429, 500, 503) or wait is None:
            break
        time.sleep(wait)
    response.raise_for_status()
    return response.json()
