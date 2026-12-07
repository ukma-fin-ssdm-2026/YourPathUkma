# Використання ШІ: Codex доповнив облік годин і кредитів #291; перевірка: pytest і лінтери.
# Використання ШІ: Codex додав регресію перевірки кредитів каталогу; перевірка: pytest.
# Використання ШІ: Codex перевірив підміну категорії в ручному плані (#288); перевірка: pytest.
# Для #289 Codex перевірив серверний прогноз і ліміт при несумісній категорії. Перевірка: pytest.
"""Тести POST /api/v1/plans/validate і регресія POST /api/v1/plans після винесення правил.

Використання ШІ: Codex налаштував профіль четвертокурсника для тесту навантаження. Перевірка: pytest.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from src.api.main import app
from src.api.onboarding import get_onboarded_student
from src.api.routes.plans import PlanItem, collect_rule_errors
from src.db import enums
from src.db.models.history import AcademicRecord
from src.db.models.users import StudentProfile
from src.db.session import session_factory

client = TestClient(app)
AUTH = {"Authorization": "Bearer test"}


def _plan(items):
    return {"academic_year": 2026, "course": 2, "items": items}


def _item(course_id, credits, trimester=1, free=False):
    return {
        "course_id": course_id,
        "title": f"Дисципліна {course_id}",
        "trimester": trimester,
        "credits": credits,
        "is_free_elective": free,
    }


def test_validate_reports_catalog_credit_mismatch():
    response = client.post("/api/v1/plans/validate", json=_plan([_item(101, 1.0)]), headers=AUTH)
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is False
    assert "COURSE_DATA_MISMATCH" in {error["code"] for error in data["errors"]}
    assert data["summary"]["total_credits"] == 5.0


def test_manual_plan_cannot_hide_free_choice_credits():
    with session_factory()() as db:
        record = AcademicRecord(
            student_id=42,
            academic_year=2025,
            course_year=2,
            title="Раніше зарахований вільний вибір",
            credits=23,
            trimester=enums.Trimester.AUTUMN,
            category=enums.AcademicCategory.FREE_CHOICE,
            source=enums.RecordSource.SELF_DECLARED,
        )
        db.add(record)
        db.commit()
        record_id = record.id

    try:
        for free, expected_code in [(False, "FREE_ELECTIVE_FLAG_MISMATCH"), (True, "FREE_ELECTIVE_TOTAL_EXCEEDED")]:
            body = _plan([_item(101, 5.0), _item(205, 3.0, trimester=2, free=free)])
            preview = client.post("/api/v1/plans/validate", json=body, headers=AUTH)
            assert preview.status_code == 200, preview.text
            assert preview.json()["valid"] is False
            assert {expected_code, "FREE_ELECTIVE_TOTAL_EXCEEDED"} <= {
                error["code"] for error in preview.json()["errors"]
            }
            assert preview.json()["summary"]["free_elective_credits"] == 3.0
            assert preview.json()["summary"]["free_elective_used_all_years"] == 26.0

            create = client.post("/api/v1/plans", json=body, headers=AUTH)
            assert create.status_code == 422, create.text
            assert {expected_code, "FREE_ELECTIVE_TOTAL_EXCEEDED"} <= {
                detail["code"] for detail in create.json()["details"]
            }
    finally:
        with session_factory()() as db:
            db.execute(delete(AcademicRecord).where(AcademicRecord.id == record_id))
            db.commit()


def test_validate_requires_token():
    app.dependency_overrides.clear()
    response = client.post("/api/v1/plans/validate", json=_plan([_item(101, 5.0)]))
    assert response.status_code == 401


def test_validate_plan_without_hours_is_incomplete():
    body = _plan([_item(101, 5.0, trimester=1), _item(205, 3.0, trimester=2, free=True)])
    response = client.post("/api/v1/plans/validate", json=body, headers=AUTH)
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is False
    assert "WORKLOAD_DATA_INCOMPLETE" in {w["code"] for w in data["warnings"]}
    assert data["errors"] == []
    assert data["summary"]["total_credits"] == 8.0
    assert data["summary"]["free_elective_remaining"] == 22.0
    # Other integration tests replace demo history. Exact annual-source cases
    # use isolated transactions in test_workload_api.py.
    by_trimester = data["summary"]["credits_by_trimester"]
    assert by_trimester["1"] >= 5.0
    assert by_trimester["2"] >= 3.0
    assert sum(by_trimester.values()) == data["summary"]["year_total_credits"]


def test_validate_adds_only_owners_free_choice_history():
    with session_factory()() as db:
        records = [
            AcademicRecord(
                student_id=student_id,
                academic_year=2025,
                course_year=2,
                title="Тест вільного вибору",
                credits=credits,
                trimester=enums.Trimester.AUTUMN,
                category=enums.AcademicCategory.FREE_CHOICE,
                source=enums.RecordSource.SELF_DECLARED,
            )
            for student_id, credits in [(42, 9), (1, 12)]
        ]
        db.add_all(records)
        db.commit()
        record_ids = [record.id for record in records]
    try:
        for current, expected, remaining in [(6, 12, 13), (20, 12, 13)]:
            response = client.post("/api/v1/plans/validate", json=_plan([_item(205, current, trimester=2, free=True)]))
            assert response.status_code == 200, response.text
            summary = response.json()["summary"]
            assert summary["free_elective_used_all_years"] == expected
            assert summary["free_elective_remaining"] == remaining
    finally:
        with session_factory()() as db:
            db.execute(delete(AcademicRecord).where(AcademicRecord.id.in_(record_ids)))
            db.commit()


def test_validate_returns_200_with_errors_for_business_rule_violation():
    body = _plan([_item(101, 5.0), _item(205, 28.0, trimester=2, free=True)])
    response = client.post("/api/v1/plans/validate", json=body, headers=AUTH)
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is False
    assert {e["code"] for e in data["errors"]} == {"COURSE_DATA_MISMATCH"}


def test_validate_reports_duplicates_and_only_free_electives():
    body = _plan([_item(205, 3.0, free=True), _item(205, 3.0, free=True)])
    response = client.post("/api/v1/plans/validate", json=body, headers=AUTH)
    codes = [e["code"] for e in response.json()["errors"]]
    assert {"DUPLICATE_COURSE", "ONLY_FREE_ELECTIVES", "COURSE_DATA_MISMATCH"} <= set(codes)


def test_validate_schema_violation_is_422():
    body = _plan([_item(101, 5.0, trimester=5)])
    response = client.post("/api/v1/plans/validate", json=body, headers=AUTH)
    assert response.status_code == 422


def test_create_plan_still_rejects_business_rule_violation(monkeypatch):
    """Регресія: рефакторинг правил не змінив поведінку POST /plans (422 + текст про ліміт).

    Звірка з каталогом вимагає реальних кредитів (у демо-каталозі вільного вибору лише 3 кредити),
    тому ліміт вільного вибору тимчасово знижено до 2.
    """
    monkeypatch.setattr("src.services.plan_rules.FREE_ELECTIVE_LIMIT", 2.0)
    body = _plan([_item(101, 5.0), _item(205, 3.0, trimester=2, free=True)])
    response = client.post("/api/v1/plans", json=body, headers=AUTH)
    assert response.status_code == 422
    messages = [detail["message"] for detail in response.json()["details"]]
    assert any(m.startswith("FREE_ELECTIVE_LIMIT_EXCEEDED") and "3 > 2" in m for m in messages)


def test_create_plan_fourth_course_with_load_levels_is_rejected(monkeypatch):
    """Інтеграційний рівень правила FR-003: 4 курс не може надсилати рівні навантаження."""
    profile = StudentProfile(user_id=42, course_year=4, specialty="Інженерія програмного забезпечення")
    monkeypatch.setitem(app.dependency_overrides, get_onboarded_student, lambda: profile)
    body = {**_plan([_item(101, 5.0)]), "course": 4, "load_levels": {"autumn": "low"}}
    response = client.post("/api/v1/plans", json=body, headers=AUTH)
    assert response.status_code == 422
    messages = [detail["message"] for detail in response.json()["details"]]
    assert any(m.startswith("LOAD_LEVELS_NOT_ALLOWED") for m in messages)


def _plan_item(course_id, credits, free=False):
    return PlanItem(**_item(course_id, credits, free=free))


@pytest.mark.parametrize(
    "items, expected_codes",
    [
        ([_plan_item(101, 5.0), _plan_item(205, 3.0, free=True)], []),
        ([_plan_item(101, 5.0), _plan_item(101, 5.0)], ["DUPLICATE_COURSE"]),
        ([_plan_item(205, 3.0, free=True)], ["ONLY_FREE_ELECTIVES"]),
        ([_plan_item(101, 5.0), _plan_item(205, 26.0, free=True)], ["FREE_ELECTIVE_LIMIT_EXCEEDED"]),
        ([_plan_item(101, 5.0), _plan_item(205, 25.0, free=True)], []),
    ],
    ids=["valid", "duplicate", "only_free_electives", "free_limit_exceeded", "free_limit_boundary"],
)
def test_collect_rule_errors(items, expected_codes):
    """TP-08: модульний тест правил без HTTP і БД."""
    assert [e.code for e in collect_rule_errors(items)] == expected_codes
