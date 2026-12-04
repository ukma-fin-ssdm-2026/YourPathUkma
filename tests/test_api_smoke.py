"""
Smoke-тести API для CI: перевіряють, що ключові кінцеві точки повертають очікувані статус-коди.

Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: локальний запуск pytest,
виконання в GitHub Actions.
"""

from fastapi.testclient import TestClient

from src.api.main import app
from src.db.models.catalog import Course
from src.db.session import session_factory

client = TestClient(app)
AUTH = {"Authorization": "Bearer test"}


def test_disciplines_requires_auth():
    app.dependency_overrides.clear()
    r = client.get("/api/v1/disciplines")
    assert r.status_code == 401
    assert r.json()["code"] == "UNAUTHORIZED"


def test_plans_requires_auth():
    app.dependency_overrides.clear()
    assert client.get("/api/v1/plans").status_code == 401


def test_blank_token_rejected():
    app.dependency_overrides.clear()
    r = client.get("/api/v1/plans", headers={"Authorization": "Bearer  "})
    assert r.status_code == 401


def test_disciplines_list_ok():
    r = client.get("/api/v1/disciplines", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert "disciplines" in body and "pagination" in body


def test_disciplines_search_is_case_insensitive_and_combines_with_filters():
    params = {"q": "  ПРОГРАМУВАННЯ  ", "discipline_type": "elective", "trimester": 1}
    response = client.get("/api/v1/disciplines", params=params, headers=AUTH)
    assert response.status_code == 200
    assert [course["id"] for course in response.json()["disciplines"]] == [101]
    literal = client.get("/api/v1/disciplines", params={"q": "%"}, headers=AUTH)
    assert literal.json()["pagination"]["total"] == 0


def test_catalog_lists_and_filters_faculties():
    faculties = {101: "Факультет природничих наук", 102: "Факультет інформатики"}
    with session_factory()() as db:
        old = {course_id: db.get(Course, course_id).faculty for course_id in faculties}
        old_year = db.get(Course, 101).recommended_year
        db.get(Course, 101).recommended_year = 1
        for course_id, faculty in faculties.items():
            db.get(Course, course_id).faculty = faculty
        db.commit()
    try:
        options = client.get("/api/v1/disciplines/faculties", headers=AUTH)
        assert options.status_code == 200
        assert set(faculties.values()) <= set(options.json()["faculties"])
        filtered = client.get(
            "/api/v1/disciplines", params={"faculty": faculties[101], "recommended_year": 1}, headers=AUTH
        )
        assert [row["id"] for row in filtered.json()["disciplines"]] == [101]
    finally:
        with session_factory()() as db:
            db.get(Course, 101).recommended_year = old_year
            for course_id, faculty in old.items():
                db.get(Course, course_id).faculty = faculty
            db.commit()


def test_unknown_plan_returns_404():
    assert client.get("/api/v1/plans/999999", headers=AUTH).status_code == 404


def test_health_ok():
    assert client.get("/health").status_code == 200


def test_openapi_has_all_endpoints():
    paths = client.get("/openapi.json").json()["paths"]
    assert {
        "/api/v1/plans",
        "/api/v1/plans/{plan_id}",
        "/api/v1/disciplines",
        "/api/v1/disciplines/{discipline_id}",
    } <= set(paths)


def test_openapi_has_new_endpoints():
    paths = client.get("/openapi.json").json()["paths"]
    assert {
        "/api/v1/config",
        "/api/v1/auth/microsoft",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/directions",
        "/api/v1/instructors",
        "/api/v1/plans/validate",
    } <= set(paths)
