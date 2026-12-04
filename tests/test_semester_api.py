"""Використання ШІ: Codex додав API-регресії пропозицій; перевірка: pytest."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from src.api.main import app
from src.db.models import Course, IndividualPlan, PlanItem
from src.db.session import session_factory


@pytest.fixture
def semester_course():
    with session_factory()() as db:
        course = db.get(Course, 101)
        old = course.semesters, course.semester_mode
        seed_plan = db.get(IndividualPlan, 2)
        seed_status = seed_plan.status
        from src.db.enums import PlanStatus

        seed_plan.status = PlanStatus.DRAFT
        course.semester_mode = "continuation"
        course.semesters = [
            {"number": 3, "season": "Осінь", "credits": 3, "weekly_hours": 2},
            {"number": 4, "season": "Весна", "credits": 4, "weekly_hours": 5},
        ]
        db.commit()
    created = []
    yield created
    with session_factory()() as db:
        db.execute(delete(PlanItem).where(PlanItem.plan_id.in_(created)))
        db.execute(delete(IndividualPlan).where(IndividualPlan.id.in_(created)))
        course = db.get(Course, 101)
        course.semesters, course.semester_mode = old
        db.get(IndividualPlan, 2).status = seed_status
        db.commit()


def test_continuation_plan_requires_all_terms_and_uses_term_credits(semester_course):
    client = TestClient(app)
    items = [
        {"course_id": 101, "title": "Курс", "trimester": 1, "credits": 3},
        {"course_id": 101, "title": "Курс", "trimester": 2, "credits": 4},
    ]
    body = {"academic_year": 2028, "course": 2, "items": items}
    assert client.post("/api/v1/plans", json={**body, "items": items[:1]}).status_code == 422
    mismatch = [items[0], {**items[1], "is_free_elective": True}]
    assert client.post("/api/v1/plans", json={**body, "items": mismatch}).status_code == 422
    response = client.post("/api/v1/plans", json=body)
    assert response.status_code == 201, response.text
    semester_course.append(response.json()["id"])
    assert response.json()["total_credits"] == 7
    assert [item["credits"] for item in response.json()["items"]] == [3, 4]
    assert client.get(f"/api/v1/plans/{response.json()['id']}").json()["total_credits"] == 7
    with session_factory()() as db:
        course = db.get(Course, 101)
        course.semesters = [{**row, "credits": None} if row["season"] == "Весна" else row for row in course.semesters]
        db.commit()
    saved = client.get(f"/api/v1/plans/{response.json()['id']}").json()
    spring = next(item for item in saved["items"] if item["trimester"] == 2)
    assert spring["credits"] == 0
    assert spring["credits_complete"] is False


def test_alternative_semester_is_visible_and_validated(semester_course):
    with session_factory()() as db:
        db.get(Course, 101).semester_mode = "alternatives"
        db.commit()
    client = TestClient(app)
    catalog = client.get("/api/v1/disciplines", params={"trimester": 2, "min_credits": 4}).json()
    assert 101 in {course["id"] for course in catalog["disciplines"]}
    item = {"course_id": 101, "title": "Курс", "trimester": 2, "credits": 4}
    body = {"academic_year": 2028, "course": 2, "items": [item]}
    assert client.post("/api/v1/plans", json={**body, "items": [{**item, "credits": 3}]}).status_code == 422
    response = client.post("/api/v1/plans", json=body)
    assert response.status_code == 201, response.text
    semester_course.append(response.json()["id"])
    assert response.json()["total_credits"] == 4


def test_history_and_approved_plan_do_not_double_count_a_semester(semester_course):
    from src.api.plan_checks import get_student_credit_summary
    from src.db import enums
    from src.db.models.history import AcademicRecord

    client = TestClient(app)
    body = {
        "academic_year": 2028,
        "course": 2,
        "items": [
            {"course_id": 101, "title": "Курс", "trimester": 1, "credits": 3},
            {"course_id": 101, "title": "Курс", "trimester": 2, "credits": 4},
        ],
    }
    response = client.post("/api/v1/plans", json=body)
    assert response.status_code == 201, response.text
    plan_id = response.json()["id"]
    semester_course.append(plan_id)
    record_id = None
    try:
        with session_factory()() as db:
            before = get_student_credit_summary(db, 42, exclude_plan_id=2)
            db.get(IndividualPlan, plan_id).status = enums.PlanStatus.APPROVED
            record = AcademicRecord(
                student_id=42,
                academic_year=2028,
                course_year=2,
                course_id=101,
                plan_id=plan_id,
                title="Курс",
                credits=3,
                trimester=enums.Trimester.AUTUMN,
                category=enums.AcademicCategory.PROFESSIONAL,
                source=enums.RecordSource.SELF_DECLARED,
            )
            db.add(record)
            db.commit()
            record_id = record.id
            summary = get_student_credit_summary(db, 42, exclude_plan_id=2)
            assert summary.history_total == before.history_total + 3
            assert summary.committed_plans_total == before.committed_plans_total + 4
            assert summary.total_used == before.total_used + 7
            assert summary.counted_offerings >= {(101, 2028, 1), (101, 2028, 2)}
    finally:
        if record_id is not None:
            with session_factory()() as db:
                db.execute(delete(AcademicRecord).where(AcademicRecord.id == record_id))
                db.commit()


def test_history_accepts_distinct_continuation_semesters(semester_course):
    from src.db.models.history import AcademicRecord

    client = TestClient(app)
    records = [
        {"course_id": 101, "academic_year": 2028, "course_year": 2, "trimester": trimester, "category": "professional"}
        for trimester in (1, 2)
    ]
    ids = []
    try:
        response = client.post("/api/v1/me/academic-history", json={"records": records})
        assert response.status_code == 201, response.text
        ids = [item["id"] for item in response.json()["records"]]
        assert [item["credits"] for item in response.json()["records"]] == [3, 4]
        assert client.post("/api/v1/me/academic-history", json={"records": records[:1]}).status_code == 422
        other_year = {**records[0], "academic_year": 2027}
        assert client.post("/api/v1/me/academic-history", json={"records": [other_year]}).status_code == 422
    finally:
        with session_factory()() as db:
            db.execute(delete(AcademicRecord).where(AcademicRecord.id.in_(ids)))
            db.commit()


def test_profile_marks_unknown_committed_credits_incomplete(semester_course):
    from src.db import enums

    client = TestClient(app)
    items = [
        {"course_id": 101, "title": "Курс", "trimester": 1, "credits": 3},
        {"course_id": 101, "title": "Курс", "trimester": 2, "credits": 4},
    ]
    response = client.post("/api/v1/plans", json={"academic_year": 2028, "course": 2, "items": items})
    assert response.status_code == 201, response.text
    semester_course.append(response.json()["id"])
    with session_factory()() as db:
        db.get(IndividualPlan, response.json()["id"]).status = enums.PlanStatus.APPROVED
        course = db.get(Course, 101)
        course.semesters = [{**row, "credits": None} if row["season"] == "Весна" else row for row in course.semesters]
        db.commit()
    assert client.get("/api/v1/me").json()["student"]["credits"]["complete"] is False


def test_active_plans_do_not_count_exclusive_offerings_twice(semester_course):
    from types import SimpleNamespace

    from src.api.plan_checks import _collect_violations, get_student_credit_summary
    from src.db import enums
    from src.db.models.users import User

    with session_factory()() as db:
        course = db.get(Course, 101)
        course.semester_mode = "alternatives"
        student = User(ms_oid="semester-test", email="semester-test@example.test", full_name="Test")
        db.add(student)
        db.flush()
        for year, term in [(2027, enums.Trimester.AUTUMN), (2028, enums.Trimester.SPRING)]:
            plan = IndividualPlan(
                student_id=student.id, academic_year=year, course_year=2, status=enums.PlanStatus.SUBMITTED
            )
            plan.items = [PlanItem(course_id=course.id, trimester=term, category=enums.PlanItemCategory.PROFESSIONAL)]
            db.add(plan)
            db.flush()
            if year == 2027:
                candidate = SimpleNamespace(course_id=course.id, trimester=2, is_free_elective=False)
                violations = _collect_violations(db, student.id, 2028, [candidate], {course.id: course})
                assert "COURSE_OFFERING_CONFLICT" in {v.code for v in violations}
        db.flush()
        summary = get_student_credit_summary(db, student.id)
        assert summary.committed_plans_total in (3, 4)
        assert summary.complete is False
        db.rollback()


def test_history_rejects_continuation_split_across_years(semester_course):
    client = TestClient(app)
    rows = [
        {"course_id": 101, "academic_year": year, "course_year": 2, "trimester": trimester, "category": "professional"}
        for year, trimester in [(2027, 1), (2028, 2)]
    ]
    assert client.post("/api/v1/me/academic-history", json={"records": rows}).status_code == 422


def test_category_is_independent_of_student_directions_for_each_semester(semester_course):
    from src.db.models.preferences import PlanPreferences, PreferenceDirection

    with session_factory()() as db:
        prefs = PlanPreferences(student_id=42, academic_year=2028)
        prefs.directions = [PreferenceDirection(direction_id=2)]
        db.add(prefs)
        db.commit()
        prefs_id = prefs.id
    try:
        items = [
            {"course_id": 101, "title": "Курс", "trimester": 1, "credits": 3, "is_free_elective": False},
            {"course_id": 101, "title": "Курс", "trimester": 2, "credits": 4, "is_free_elective": False},
        ]
        response = TestClient(app).post("/api/v1/plans", json={"academic_year": 2028, "course": 2, "items": items})
        assert response.status_code == 201
        data = response.json()
        try:
            assert all(not item["is_free_elective"] for item in data["items"])
        finally:
            assert TestClient(app).delete(f"/api/v1/plans/{data['id']}").status_code == 204
    finally:
        with session_factory()() as db:
            db.delete(db.get(PlanPreferences, prefs_id))
            db.commit()
