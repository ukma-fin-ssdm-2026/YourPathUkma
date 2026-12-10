"""
Дані браузерного приймання (tests/e2e/seed_release_acceptance.py) проходять той самий сценарій через API.

Сценарій: студент 2 курсу з документами за 1 і 2 курси зберігає дві чернетки, подає одну, друга отримує 409,
а кредити профілю й прогноз на наступний рік збігаються з очікуваннями e2e. Перевіряє суми без браузера,
з увімкненою вимогою документів деканату, тобто так, як працює продакшн.

Використання ШІ: файл створено за допомогою Claude Code. Перевірка: pytest на SQLite, ruff.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.common import get_current_student_id
from src.api.main import app
from src.db.models.catalog import Course
from src.db.models.users import StudentProfile
from src.db.session import get_db, session_factory
from tests.e2e import seed_release_acceptance as seed

FIRST, SECOND, FREE = "Функціональне програмування", "Основи кібербезпеки", "Управління цифровим продуктом"


@pytest.fixture
def acceptance(monkeypatch):
    monkeypatch.setenv("DEANERY_DOCUMENTS_REQUIRED", "1")
    engine = session_factory()().get_bind()
    with engine.connect() as connection:
        tx = connection.begin()
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN")
        try:
            with Session(connection, join_transaction_mode="create_savepoint") as db:
                seed.seed_student(db)
                student = db.scalars(select(StudentProfile).order_by(StudentProfile.user_id.desc())).first()
                student.course_year = 2
                student.specialty = seed.DEMO_SPECIALTY
                db.flush()
                app.dependency_overrides[get_db] = lambda: db
                app.dependency_overrides[get_current_student_id] = lambda: student.user_id
                try:
                    yield TestClient(app), db
                finally:
                    app.dependency_overrides.pop(get_db, None)
                    app.dependency_overrides[get_current_student_id] = lambda: 42
        finally:
            tx.rollback()


def item(db, title, free):
    course = db.scalars(select(Course).where(Course.title == title)).first()
    return {
        "course_id": course.id,
        "title": course.title,
        "trimester": course.trimester.number,
        "credits": float(course.credits),
        "is_free_elective": free,
    }


def body(db, year, *items):
    return {
        "academic_year": year,
        "course": 2,
        "load_levels": {"autumn": "medium", "spring": "medium", "summer": "medium"},
        "items": list(items),
    }


def forecast(client, db, year):
    response = client.post("/api/v1/plans/validate", json=body(db, year, item(db, SECOND, False)))
    assert response.status_code == 200, response.text
    return response.json()["summary"]["total_credits_used_all_years"]


def test_acceptance_scenario_numbers_match_the_browser_test(acceptance):
    client, db = acceptance
    year, base = seed.ACADEMIC_YEAR, seed.HISTORY_CREDITS
    selected_total = base + seed.NORMATIVE_CREDITS + 5 + 3

    assert forecast(client, db, year + 1) == base + 4
    first = client.post("/api/v1/plans", json=body(db, year, item(db, FIRST, False), item(db, FREE, True)))
    assert first.status_code == 201, first.text
    second = client.post("/api/v1/plans", json=body(db, year, item(db, SECOND, False)))
    assert second.status_code == 201, second.text
    assert forecast(client, db, year + 1) == base + 4  # чернетки кредитів не резервують

    submitted = client.post(f"/api/v1/plans/{first.json()['id']}/submit")
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "submitted"
    conflict = client.post(f"/api/v1/plans/{second.json()['id']}/submit")
    assert conflict.status_code == 409 and conflict.json()["code"] == "ACTIVE_PLAN_ALREADY_EXISTS"

    credits = client.get("/api/v1/me").json()["student"]["credits"]
    assert (credits["total_used"], credits["free_choice_used"], credits["professional_used"]) == (selected_total, 3, 5)
    assert forecast(client, db, year + 1) == selected_total + 4
