# Використання ШІ: Codex узгодив фікстури категорій із правилом #289. Перевірка: pytest.
# Використання ШІ: Codex додав регресії неповної звірки документа й недобору 240 ECTS для #288; перевірка: pytest.
# Використання ШІ: Codex узгодив тестові напрямки з серверною класифікацією; перевірка: pytest.
# Використання ШІ: Codex оновив фікстуру знімка задачі; перевірка: pytest.
# Використання ШІ: Codex додав набір кандидатів у регресії годин; перевірка: pytest PostgreSQL.
"""Використання ШІ: Codex додав API-регресії #291.
Codex виправив ізоляцію SQLite savepoint (#320); перевірка: pytest на SQLite і PostgreSQL.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_weekly_workload import course, document

from src.api.main import app
from src.api.plan_checks import get_student_credit_summary
from src.db.enums import AcademicCategory, DocumentParseStatus, RecordSource, Trimester
from src.db.models.catalog import Course
from src.db.models.history import AcademicRecord
from src.db.models.users import StudentProfile
from src.db.session import get_db, session_factory


@pytest.fixture
def api():
    engine = session_factory()().get_bind()
    with engine.connect() as connection:
        tx = connection.begin()
        # sqlite3 legacy transaction control does not emit BEGIN for a
        # SAVEPOINT. Start the outer DB transaction explicitly so route
        # commits release only the savepoint and fixture rollback removes data.
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN")
        try:
            with Session(connection, join_transaction_mode="create_savepoint") as db:
                db.get(StudentProfile, 42).course_year = 3
                app.dependency_overrides[get_db] = lambda: db
                try:
                    yield TestClient(app), db
                finally:
                    app.dependency_overrides.pop(get_db, None)
        finally:
            tx.rollback()


def payload(c):
    return {
        "academic_year": 2029,
        "course": 3,
        "load_levels": {"autumn": "low", "spring": "medium", "summer": "medium"},
        "items": [
            {
                "course_id": c.id,
                "title": c.title,
                "trimester": 1,
                "credits": float(c.credits),
                "is_free_elective": False,
            }
        ],
    }


def classify_as_professional(db, c):
    c.program_categories = [{"name": db.get(StudentProfile, 42).specialty, "type": "Професійно-орієнтована"}]


@pytest.mark.parametrize("annual", [56.9, 57, 60, 65])
def test_validate_annual_api(api, annual):
    client, db = api
    c = course(db, "api-annual", hours=20)
    classify_as_professional(db, c)
    n = course(db, "api-norm", hours=0)
    document(db, [(n, annual - 5)])
    response = client.post("/api/v1/plans/validate", json=payload(c))
    assert response.status_code == 200
    data = response.json()
    assert data["summary"]["year_total_credits"] == annual
    assert data["summary"]["workload_by_trimester"]["1"]["level"] == "medium"
    assert ("YEAR_CREDITS_BELOW_MIN" in {v["code"] for v in data["warnings"]}) == (annual < 57)


@pytest.mark.parametrize("hours,submit_code", [(25, 200), (25.1, 422), (None, 200)])
def test_validate_draft_submit_share_workload(api, hours, submit_code):
    client, db = api
    c = course(db, "api-submit", hours=hours)
    classify_as_professional(db, c)
    doc = document(db, [(course(db, "api-submit-normative", hours=0), 4)])
    doc.parse_rows = [{"course_id": doc.normative_courses[0].course_id}]
    db.flush()
    body = payload(c)
    validation = client.post("/api/v1/plans/validate", json=body).json()
    assert validation["valid"] == (hours == 25)
    if hours is None:
        assert "WORKLOAD_DATA_INCOMPLETE" in {v["code"] for v in validation["warnings"]}
    draft = client.post("/api/v1/plans", json=body)
    assert draft.status_code == 201, draft.text
    response = client.post(f"/api/v1/plans/{draft.json()['id']}/submit")
    assert response.status_code == submit_code, response.text
    if hours == 25.1:
        assert "WEEKLY_LOAD_EXCEEDED" in response.text


def test_submit_rechecks_changed_catalog_category_without_reclassifying_history(api):
    from src.db.enums import PlanStatus
    from src.db.models.plans import IndividualPlan

    client, db = api
    elective = course(db, "category-change-draft")
    previous = course(db, "category-change-history")
    for discipline in (elective, previous):
        classify_as_professional(db, discipline)
    db.add(
        AcademicRecord(
            student_id=42,
            course_id=previous.id,
            academic_year=2025,
            course_year=2,
            title=previous.title,
            credits=5,
            trimester=Trimester.AUTUMN,
            category=AcademicCategory.PROFESSIONAL,
            source=RecordSource.ADMIN,
        )
    )
    db.flush()
    draft = client.post("/api/v1/plans", json=payload(elective))
    assert draft.status_code == 201, draft.text
    plan_id = draft.json()["id"]
    before = get_student_credit_summary(db, 42)

    for discipline in (elective, previous):
        discipline.program_categories = None
        discipline.legacy_professional = True
    db.flush()

    response = client.post(f"/api/v1/plans/{plan_id}/submit")
    assert response.status_code == 422, response.text
    assert "FREE_ELECTIVE_FLAG_MISMATCH" in {detail["code"] for detail in response.json()["details"]}
    # Використання ШІ: Codex перевірив повторну категоризацію при ручному PUT (#289). Перевірка: pytest.
    update = client.put(f"/api/v1/plans/{plan_id}", json=payload(elective))
    assert update.status_code == 422, update.text
    assert "FREE_ELECTIVE_FLAG_MISMATCH" in {detail["code"] for detail in update.json()["details"]}
    assert db.get(IndividualPlan, plan_id).status == PlanStatus.DRAFT
    after = get_student_credit_summary(db, 42)
    assert after.professional_used == before.professional_used
    assert after.free_choice_used == before.free_choice_used
    assert after.counted_credits[(previous.id, 2025, Trimester.AUTUMN.number)] == (5, False)


@pytest.mark.parametrize("course_year,program_total", [(3, 239), (4, 239), (4, 240)])
def test_program_credit_shortfall_does_not_block_submit(api, course_year, program_total):
    client, db = api
    db.get(StudentProfile, 42).course_year = course_year
    elective = course(db, "api-program-elective", hours=4)
    classify_as_professional(db, elective)
    doc = document(db, [(course(db, "api-program-normative", hours=0), 4)])
    doc.parse_rows = [{"course_id": doc.normative_courses[0].course_id}]
    db.flush()
    body = payload(elective)
    body["course"] = course_year
    if course_year == 4:
        del body["load_levels"]

    baseline = get_student_credit_summary(db, 42, candidate_academic_year=body["academic_year"])
    db.add(
        AcademicRecord(
            student_id=42,
            academic_year=2025,
            course_year=2,
            title="Попередні профорієнтовні дисципліни",
            credits=program_total - baseline.total_used - float(elective.credits),
            trimester=Trimester.AUTUMN,
            category=AcademicCategory.PROFESSIONAL,
            source=RecordSource.SELF_DECLARED,
        )
    )
    db.flush()

    response = client.post("/api/v1/plans/validate", json=body)
    assert response.status_code == 200, response.text
    validation = response.json()
    assert validation["valid"] is True
    assert validation["summary"]["total_credits_used_all_years"] == program_total
    warnings = {issue["code"]: issue["message"] for issue in validation["warnings"]}
    assert "YEAR_CREDITS_BELOW_MIN" in warnings
    warning = warnings.get("PROGRAM_CREDITS_BELOW_TARGET")
    if course_year == 4 and program_total < 240:
        assert warning and "239 із 240 ECTS" in warning
    else:
        assert warning is None

    draft = client.post("/api/v1/plans", json=body)
    assert draft.status_code == 201, draft.text
    submit = client.post(f"/api/v1/plans/{draft.json()['id']}/submit")
    assert submit.status_code == 200, submit.text


def test_missing_document_keeps_validation_available(api):
    client, db = api
    c = course(db, "no-document", hours=1)
    classify_as_professional(db, c)
    db.flush()
    data = client.post("/api/v1/plans/validate", json=payload(c)).json()
    assert not data["valid"]
    assert not data["errors"]
    assert "WORKLOAD_DATA_INCOMPLETE" in {v["code"] for v in data["warnings"]}
    assert not data["summary"]["workload_complete"]
    draft = client.post("/api/v1/plans", json=payload(c))
    assert draft.status_code == 201, draft.text
    submitted = client.post(f"/api/v1/plans/{draft.json()['id']}/submit")
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["deanery_document_id"] is None


@pytest.mark.parametrize("elective_hours,submit_code", [(23, 200), (23.1, 422)])
def test_partially_reconciled_document_keeps_known_workload(api, elective_hours, submit_code):
    client, db = api
    elective = course(db, "partial-elective", hours=elective_hours)
    classify_as_professional(db, elective)
    normative = course(db, "partial-normative", hours=2)
    doc = document(db, [(normative, 4)])
    doc.parse_status = DocumentParseStatus.FAILED
    doc.parse_rows = [
        {"course_id": normative.id, "error": None},
        {"course_id": None, "error": "Не знайдено в каталозі"},
    ]
    db.flush()

    body = payload(elective)
    data = client.post("/api/v1/plans/validate", json=body).json()
    assert not data["valid"]
    assert not data["summary"]["workload_complete"]
    assert data["summary"]["year_total_credits"] == 9
    autumn = data["summary"]["workload_by_trimester"]["1"]
    assert autumn["known_weekly_hours"] == elective_hours + 2
    assert not autumn["complete"]
    assert autumn["level"] is None
    assert "WORKLOAD_DATA_INCOMPLETE" in {warning["code"] for warning in data["warnings"]}
    assert ("WEEKLY_LOAD_EXCEEDED" in {error["code"] for error in data["errors"]}) == (submit_code == 422)

    draft = client.post("/api/v1/plans", json=body)
    assert draft.status_code == 201, draft.text
    submit = client.post(f"/api/v1/plans/{draft.json()['id']}/submit")
    assert submit.status_code == submit_code, submit.text
    if submit_code == 200:
        assert submit.json()["deanery_document_id"] == doc.id
    else:
        assert "WEEKLY_LOAD_EXCEEDED" in submit.text


@pytest.mark.parametrize("hours", [26, None, 24])
def test_ai_uses_same_hour_rules(api, hours):
    from src.ai.adapter import _validate_and_save
    from src.ai.prompt_builder import build_context
    from src.ai.response_parser import LLMResponse
    from src.db import enums
    from src.db.models.ai import PlanGeneration

    client, db = api
    c = course(db, "ai-hours", hours=hours)
    classify_as_professional(db, c)
    document(db)
    snapshot = {
        "direction_ids": [3],
        "load_levels": {"autumn": "medium", "spring": "medium", "summer": "medium"},
        "unwanted_instructor_ids": [],
        "preferred_instructor_ids": [],
        "include_free_electives": True,
        "wants_certificate": False,
        "certificate_program_id": None,
    }
    gen = PlanGeneration(
        student_id=42, academic_year=2029, preferences_snapshot={"version": 1, "preferences": snapshot}
    )
    db.add(gen)
    db.flush()
    response = LLMResponse.model_validate(
        {
            "plan": [{"course_id": c.id, "trimester": "autumn", "category": "professional", "explanation": "test"}],
            "alternatives": [],
            "notices": [],
        }
    )
    ctx = build_context(db, 42, 2029, preferences_snapshot=snapshot)
    ctx.student_course_year = 4
    if hours == 26:
        with pytest.raises(ValueError, match="25"):
            _validate_and_save(db, gen, response, ctx, 1)
        assert gen.status == enums.GenerationStatus.PENDING
    else:
        plan = _validate_and_save(db, gen, response, ctx, 1)
        if hours is None:
            assert "WORKLOAD_DATA_INCOMPLETE" in {n.code for n in gen.notices}
        else:
            assert plan.load_autumn == enums.LoadLevel.HIGH


def test_moderation_preserves_hours_for_all_semesters(api):
    from types import SimpleNamespace

    from src.api.routes.admin.sync import CoursePayload, _apply_change
    from src.db import enums

    _, db = api
    semesters = [
        {"number": 5, "season": "Осінь", "credits": 3, "weekly_hours": 2.5},
        {"number": 6, "season": "Весна", "credits": 4, "weekly_hours": 4},
    ]
    data = CoursePayload(
        saz_code="moderated-hours",
        title="Години після модерації",
        credits=3,
        trimester=1,
        recommended_year=3,
        kind=enums.CourseKind.ELECTIVE,
        semesters=semesters,
        semester_mode="alternatives",
    )
    pending = SimpleNamespace(change_type=enums.ModerationChangeType.ADD, sync_job_id=None, course_id=None)
    _apply_change(db, pending, None, data)
    c = db.get(Course, pending.course_id)
    assert c.semesters == semesters
    assert c.semester_mode == "alternatives"
    _apply_change(
        db,
        SimpleNamespace(change_type=enums.ModerationChangeType.UPDATE, sync_job_id=None),
        c,
        CoursePayload(semesters=[{**semesters[0], "weekly_hours": 0}]),
    )
    db.flush()
    db.expire(c)
    assert c.semesters[0]["weekly_hours"] == 0
    assert c.semester_mode == "unknown"


def test_ai_saves_continuation_alternatives_for_each_semester(api):
    from src.ai.adapter import _validate_and_save
    from src.ai.prompt_builder import build_context
    from src.ai.response_parser import LLMResponse
    from src.db.models.ai import PlanGeneration

    _, db = api
    courses = [course(db, f"ai-continuation-{i}") for i in range(3)]
    for c in courses:
        classify_as_professional(db, c)
        c.semester_mode = "continuation"
        c.semesters = [
            {"number": 5, "season": "Осінь", "credits": 3, "weekly_hours": 2},
            {"number": 6, "season": "Весна", "credits": 4, "weekly_hours": 4},
        ]
    document(db)
    snapshot = {
        "direction_ids": [3],
        "load_levels": {"autumn": "medium", "spring": "medium", "summer": "medium"},
        "unwanted_instructor_ids": [],
        "preferred_instructor_ids": [],
        "include_free_electives": True,
        "wants_certificate": False,
        "certificate_program_id": None,
    }
    gen = PlanGeneration(
        student_id=42, academic_year=2029, preferences_snapshot={"version": 1, "preferences": snapshot}
    )
    db.add(gen)
    db.flush()
    response = LLMResponse.model_validate(
        {
            "plan": [
                {"course_id": courses[0].id, "trimester": season, "category": "professional", "explanation": "test"}
                for season in ("autumn", "spring")
            ],
            "alternatives": [
                {
                    "for_course_id": courses[0].id,
                    "alternatives": [{"course_id": c.id, "explanation": "test"} for c in courses[1:]],
                }
            ],
        }
    )
    ctx = build_context(db, 42, 2029, preferences_snapshot=snapshot)
    plan = _validate_and_save(db, gen, response, ctx, 1)
    assert plan.total_credits == 7
    assert {item.trimester.value for item in plan.items} == {"autumn", "spring"}
    assert all(len(item.alternatives) == 2 for item in plan.items)
    assert all(alt.trimester == item.trimester for item in plan.items for alt in item.alternatives)


# Використання ШІ: Codex перевірив нормативні кредити й години у зібраному контексті; перевірка: pytest.
def test_ai_context_includes_deanery_credits_and_hours(api):
    from src.ai.prompt_builder import build_context

    _, db = api
    c = course(db, "ai-normative-context", hours=7)
    document(db, [(c, 8)])
    ctx = build_context(db, 42, 2029)
    assert ctx.normative_load["autumn"] == {"credits": 8.0, "weekly_hours": 7.0, "complete": True}
