"""Тести системних кінцевих точок: GET /api/v1/config.

Використання ШІ: оновлено перевірку plan_export: True (#296) за допомогою Antigravity (Gemini 2.5 Pro).
Перевірка: pytest.
"""

import pytest
from fastapi.testclient import TestClient

from src.api.main import app

client = TestClient(app)


def test_config_is_public_and_has_limits():
    response = client.get("/api/v1/config")
    assert response.status_code == 200
    body = response.json()
    assert body["limits"]["total_credits"] == 240
    assert body["limits"]["free_choice_credits"] == 25
    assert body["features"]["saz_sync"] is False
    assert body["features"]["plan_export"] is True  # експорт реалізовано (#296)
    assert response.headers["cache-control"] == "max-age=300"


def test_certificate_programs_feature_is_off_by_default_and_env_enables_it(monkeypatch):
    monkeypatch.delenv("CERTIFICATE_PROGRAMS", raising=False)
    assert client.get("/api/v1/config").json()["features"]["certificate_programs"] is False
    monkeypatch.setenv("CERTIFICATE_PROGRAMS", "1")
    assert client.get("/api/v1/config").json()["features"]["certificate_programs"] is True


@pytest.mark.parametrize(
    "configured, expected",
    [
        (None, None),
        ("   ", None),
        ("https://example.ukma.edu.ua/reviews", None),
        ("http://reviews.ukma.edu.ua/reviews", None),
        ("https://", None),
        ("https://user@reviews.ukma.edu.ua/reviews", None),
        (" https://reviews.ukma.edu.ua/reviews ", "https://reviews.ukma.edu.ua/reviews"),
    ],
)
def test_config_reviews_url(monkeypatch, configured, expected):
    if configured is None:
        monkeypatch.delenv("REVIEWS_URL", raising=False)
    else:
        monkeypatch.setenv("REVIEWS_URL", configured)
    assert client.get("/api/v1/config").json()["reviews_url"] == expected


# Використання ШІ: Codex перевірив безпечне ввімкнення AI; перевірка: pytest.
def test_ai_feature_requires_flag_key_and_worker(monkeypatch):
    for key in ("AI_ENABLED", "LLM_API_KEY", "AI_AUTORUN"):
        monkeypatch.delenv(key, raising=False)
    assert client.get("/api/v1/config").json()["features"]["ai_generation"] is False
    monkeypatch.setenv("AI_ENABLED", "1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    assert client.get("/api/v1/config").json()["features"]["ai_generation"] is False
    monkeypatch.setenv("AI_AUTORUN", "1")
    assert client.get("/api/v1/config").json()["features"]["ai_generation"] is True


def test_ai_start_is_disabled_without_configuration(monkeypatch):
    monkeypatch.setenv("AI_ENABLED", "0")
    # Використання ШІ: Codex узгодив тестовий запит зі схемою FR-007 (#289). Перевірка: pytest.
    response = client.post("/api/v1/plan-generations", json={"academic_year": 2027, "direction_ids": [1]})
    assert response.status_code == 503
    assert response.json()["code"] == "AI_DISABLED"


def test_ai_feature_rejects_malformed_provider_configuration(monkeypatch):
    monkeypatch.setenv("AI_ENABLED", "1")
    monkeypatch.setenv("AI_AUTORUN", "1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_API_BASE_URL", "https://[invalid")
    assert client.get("/api/v1/config").json()["features"]["ai_generation"] is False
