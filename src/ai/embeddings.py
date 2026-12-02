# Використання ШІ: Codex додав необов’язковий embeddings-клієнт; перевірка: pytest, Ruff.
"""Gemini text embeddings. No implicit credential reuse; configuration failures disable it."""

import math
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx


@dataclass(frozen=True)
class EmbeddingSettings:
    api_key: str = field(repr=False)
    model: str
    base_url: str
    dimensions: int
    timeout: float


class EmbeddingError(Exception):
    """Safe diagnostic, never contains provider response, key, or source text."""


def settings():
    if os.getenv("EMBEDDINGS_ENABLED", "0") != "1":
        return None
    key = os.getenv("EMBEDDING_API_KEY", "").strip()
    model = os.getenv("EMBEDDING_MODEL", "").strip()
    base = os.getenv("EMBEDDING_API_BASE_URL", "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    try:
        dimensions = int(os.getenv("EMBEDDING_DIMENSIONS", "768"))
        timeout = float(os.getenv("EMBEDDING_TIMEOUT_SECONDS", "10"))
        parsed = urlsplit(base)
        _ = parsed.port
        if (
            not key
            or not re.fullmatch(r"gemini-embedding-[a-z0-9.-]+", model)
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or not 128 <= dimensions <= 3072
            or not math.isfinite(timeout)
            or not 0 < timeout <= 30
        ):
            return None
    except (ValueError, TypeError):
        return None
    return EmbeddingSettings(key, model, base, dimensions, timeout)


def valid_vector(values, dimensions):
    try:
        return (
            isinstance(values, list)
            and len(values) == dimensions
            and all(type(v) in (int, float) and math.isfinite(v) for v in values)
            and any(v != 0 for v in values)
        )
    except (ValueError, OverflowError, TypeError):
        return False


def cosine(left, right):
    if not valid_vector(left, len(right)) or not valid_vector(right, len(left)):
        return 0.0
    # Scale before normalization, avoiding overflow even for malformed huge values.
    scale_a, scale_b = max(abs(x) for x in left), max(abs(x) for x in right)
    a = [v / scale_a for v in left]
    b = [v / scale_b for v in right]
    return max(
        -1.0,
        min(
            1.0,
            sum(x * y for x, y in zip(a, b, strict=True))
            / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(x * x for x in b))),
        ),
    )


def embed_text(config, text, *, transport=None):
    payload = {
        "model": "models/" + config.model,
        "content": {"parts": [{"text": text}]},
        "outputDimensionality": config.dimensions,
    }
    if config.model == "gemini-embedding-001":
        payload["taskType"] = "RETRIEVAL_QUERY" if text.startswith("task: search result") else "RETRIEVAL_DOCUMENT"
    try:
        with httpx.Client(timeout=config.timeout, transport=transport, follow_redirects=False) as client:
            response = client.post(
                config.base_url + "/models/" + config.model + ":embedContent",
                headers={"x-goog-api-key": config.api_key},
                json=payload,
            )
        if response.status_code != 200:
            raise EmbeddingError(f"embedding_http_{response.status_code}")
        if len(response.content) > 128 * 1024:
            raise EmbeddingError("embedding_response_too_large")
        values = response.json()["embedding"]["values"]
        if not valid_vector(values, config.dimensions):
            raise EmbeddingError("embedding_invalid_vector")
        return [float(v) for v in values]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise EmbeddingError("embedding_invalid_response_or_transport") from None
