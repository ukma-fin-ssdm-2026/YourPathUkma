"""Тести збереження побажань (Preferences)."""

import pytest
from fastapi.testclient import TestClient

from src.api.main import app

client = TestClient(app)
AUTH = {"Authorization": "Bearer test"}


def test_get_preferences_not_found():
    response = client.get("/api/v1/preferences/2030", headers=AUTH)
    assert response.status_code == 404
    assert response.json()["code"] == "PREFERENCES_NOT_FOUND"


def test_put_preferences_creates_or_updates():
    # Використання ШІ: Codex перевірив збереження напрямків і незалежність категорій (#289). Перевірка: pytest.
    plan = {
        "academic_year": 2027,
        "course": 2,
        "items": [{"course_id": 101, "title": "Функціональне програмування", "trimester": 1, "credits": 5}],
    }

    def categories_and_credits():
        catalog = client.get("/api/v1/disciplines/101", headers=AUTH).json()
        profile = client.get("/api/v1/me", headers=AUTH).json()
        forecast = client.post("/api/v1/plans/validate", json=plan, headers=AUTH).json()
        return catalog["credit_category"], profile["student"]["credits"], forecast["summary"]

    before = categories_and_credits()
    assert before[0] == "professional"
    payload = {
        "academic_year": 2027,
        "load_levels": {"autumn": "low", "spring": "medium", "summer": "high"},
        "direction_ids": [2],
        "include_free_electives": True,
        "preferred_instructor_ids": [],
        "unwanted_instructor_ids": [],
        "wants_certificate": False,
        "certificate_program_id": None,
    }
    response = client.put("/api/v1/preferences/2027", json=payload, headers=AUTH)
    assert response.status_code == 200
    data = response.json()
    assert data["academic_year"] == 2027
    assert data["load_levels"]["autumn"] == "low"
    assert data["direction_ids"] == [2]

    # Перевіряємо, що GET тепер повертає ці побажання
    get_response = client.get("/api/v1/preferences/2027", headers=AUTH)
    assert get_response.status_code == 200
    updated = client.put("/api/v1/preferences/2027", json={**payload, "direction_ids": [1, 2, 3]}, headers=AUTH)
    assert updated.status_code == 200, updated.text
    assert updated.json()["direction_ids"] == [1, 2, 3]
    assert categories_and_credits() == before


@pytest.mark.parametrize(
    "payload", [{}, {"direction_ids": []}, {"direction_ids": [1, 2, 3, 4]}, {"direction_ids": [999]}]
)
def test_put_preferences_rejects_invalid_direction_selection(payload):
    response = client.put("/api/v1/preferences/2030", json=payload, headers=AUTH)
    assert response.status_code == 422, response.text
    assert any(detail["field"] == "direction_ids" for detail in response.json()["details"])
    assert client.get("/api/v1/preferences/2030", headers=AUTH).status_code == 404
