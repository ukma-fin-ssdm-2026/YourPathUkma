# Використання ШІ: Codex додав регресії embeddings; перевірка: pytest.
import math

import httpx
import pytest

from src.ai.embeddings import EmbeddingError, cosine, embed_text, settings


def enable(monkeypatch):
    monkeypatch.setenv("EMBEDDINGS_ENABLED", "1")
    monkeypatch.setenv("EMBEDDING_API_KEY", "test-private-key")
    monkeypatch.setenv("EMBEDDING_MODEL", "gemini-embedding-2")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "128")


def test_disabled_or_incomplete_never_enables(monkeypatch):
    monkeypatch.delenv("EMBEDDINGS_ENABLED", raising=False)
    assert settings() is None
    enable(monkeypatch)
    monkeypatch.delenv("EMBEDDING_API_KEY")
    monkeypatch.setenv("LLM_API_KEY", "not-an-embedding-key")
    assert settings() is None


@pytest.mark.parametrize(
    "name,value",
    [
        ("EMBEDDING_DIMENSIONS", "oops"),
        ("EMBEDDING_DIMENSIONS", "0"),
        ("EMBEDDING_TIMEOUT_SECONDS", "-1"),
        ("EMBEDDING_MODEL", "../x"),
        ("EMBEDDING_API_BASE_URL", "http://example.com"),
    ],
)
def test_invalid_config_falls_back(monkeypatch, name, value):
    enable(monkeypatch)
    monkeypatch.setenv(name, value)
    assert settings() is None


def test_request_and_vector_validation(monkeypatch):
    enable(monkeypatch)

    def respond(request):
        assert request.headers["x-goog-api-key"] == "test-private-key"
        assert b"task: search result" in request.content
        return httpx.Response(200, json={"embedding": {"values": [1.0] + [0.0] * 127}})

    vector = embed_text(settings(), "task: search result | query: Data Science", transport=httpx.MockTransport(respond))
    assert len(vector) == 128
    assert cosine(vector, vector) == pytest.approx(1)


@pytest.mark.parametrize("values", [[0.0] * 128, [math.nan] * 128, [1.0] * 3, [True] * 128])
def test_malformed_vector_is_rejected(monkeypatch, values):
    enable(monkeypatch)
    # JSON NaN is tested directly because a valid JSON response cannot contain it.
    from src.ai.embeddings import valid_vector

    assert not valid_vector(values, 128)


@pytest.mark.parametrize("status", [401, 404, 429, 500])
def test_http_failure_is_safe(monkeypatch, status):
    enable(monkeypatch)
    with pytest.raises(EmbeddingError) as exc:
        embed_text(
            settings(),
            "course",
            transport=httpx.MockTransport(lambda _: httpx.Response(status, text="private response")),
        )
    assert "private" not in str(exc.value)
    assert "test-private-key" not in str(exc.value)


def test_timeout_is_sanitized(monkeypatch):
    enable(monkeypatch)

    def fail(request):
        raise httpx.ReadTimeout("private transport details", request=request)

    with pytest.raises(EmbeddingError, match="transport"):
        embed_text(settings(), "course", transport=httpx.MockTransport(fail))


def test_malformed_response_is_sanitized(monkeypatch):
    enable(monkeypatch)
    with pytest.raises(EmbeddingError):
        embed_text(
            settings(), "course", transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"embedding": {}}))
        )
