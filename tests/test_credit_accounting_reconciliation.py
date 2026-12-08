# Використання ШІ: Codex узгодив фікстури категорій із правилом #289. Перевірка: pytest.
# Використання ШІ: Codex перевірив машинні коди та частково перенесений approved-план із plan_id; перевірка: pytest.
# Використання ШІ: Codex додав регресії програмного ліміту з нормативними кредитами; перевірка: pytest.
# Використання ШІ: Codex додав регресію прогнозу кредитів #288; перевірка: pytest.
# Використання ШІ: Codex перевірив вплив вибору актуального плану на прогноз наступного року (#293). Перевірка — pytest.
"""
Тести узгодженого обліку кредитів між історією та планами (issue #288, AGENTS.md §4, §10).

Перевіряє:
1. Відтворений сценарій аудиту: студент із 240 кредитами (25 вільного вибору) в історії
   не може створити або подати план на 8 кредитів (3 вільного вибору).
2. Коректність граничних значень 25 та 240 кредитів (дозволено рівно 25 / 240, відхилено при > 25 / > 240).
3. Виключення подвійного підрахунку дисциплін, які вже потрапили з approved-плану в історію.
4. Врахування незафіксованих в історії дисциплін з активних планів (submitted/awaiting_deanery/approved).
5. Чернетки (draft) не резервують кредити одночасно проти інших чернеток.
6. Редагування власної чернетки (PUT) не рахує її двічі.
7. Ізоляція: плани та історія інших студентів не впливають на ліміти.
8. Підсумки у /me, /plans/validate та перевірках планів повертають узгоджені значення.
9. Додавання історії (POST /me/academic-history) враховує зобов'язання за активними планами.

Використання ШІ: файл створено за допомогою Antigravity (Gemini 2.5 Pro, Google DeepMind) для issue #288.
Перевірка: pytest, ruff, black, flake8, bandit.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from src.ai.prompt_builder import build_context
from src.api.main import app
from src.api.plan_checks import get_student_credit_summary
from src.db import enums as db_enums
from src.db.models import Course, IndividualPlan, PlanItem, User
from src.db.models.deanery import DeaneryPlanDocument
from src.db.models.history import AcademicRecord
from src.db.models.users import StudentProfile
from src.db.session import session_factory

client = TestClient(app)
AUTH_STUDENT_42 = {"Authorization": "Bearer test"}
YEAR = 2026


def _create_isolated_student(db, ms_oid: str, email: str, course_year: int = 3) -> int:
    user = User(ms_oid=ms_oid, email=email, full_name="Тестовий Студент")
    user.student_profile = StudentProfile(course_year=course_year, specialty="Комп'ютерні науки")
    db.add(user)
    db.flush()
    return user.id


def _add_record(
    db, student_id: int, title: str, credits: float, category: db_enums.AcademicCategory, course_id: int | None = None
) -> AcademicRecord:
    rec = AcademicRecord(
        student_id=student_id,
        academic_year=2025,
        course_year=2,
        course_id=course_id,
        title=title,
        credits=credits,
        trimester=db_enums.Trimester.AUTUMN,
        category=category,
        source=db_enums.RecordSource.SELF_DECLARED,
    )
    db.add(rec)
    return rec


# Використання ШІ: Codex перевірив архівний запис у валідації плану та AI-контексті через pytest.
@pytest.mark.parametrize("stored_record", [True, False])
def test_archived_course_is_excluded_from_a_new_plan(
    clean_student_42_records, verified_deanery_document, stored_record
):
    student_id = clean_student_42_records
    document_id = verified_deanery_document(2024, student_id)
    with session_factory()() as db:
        document = db.get(DeaneryPlanDocument, document_id)
        document.parse_rows = [
            {
                "course_id": 101,
                "raw_title": "Функціональне програмування",
                "credits": 5,
                "trimester": 1,
                "category": "professional",
            }
        ]
        if stored_record:
            record = _add_record(
                db, student_id, "Функціональне програмування", 5, db_enums.AcademicCategory.PROFESSIONAL, 101
            )
            record.academic_year = 2024
            record.source = db_enums.RecordSource.DEANERY_DOCUMENT
            record.document_id = document_id
        db.commit()
        context = build_context(db, student_id, YEAR)
        assert 101 in context.history_professional_ids
        assert 101 in context.excluded_course_ids
        assert get_student_credit_summary(db, student_id).history_total == 5

    body = {
        "academic_year": YEAR,
        "course": 2,
        "items": [{"course_id": 101, "title": "ФП", "trimester": 1, "credits": 5}],
    }
    response = client.post("/api/v1/plans/validate", json=body, headers=AUTH_STUDENT_42)
    assert response.status_code == 200
    assert any(issue["code"] == "COURSE_ALREADY_COMPLETED" for issue in response.json()["errors"])
    response = client.post("/api/v1/plans", json=body, headers=AUTH_STUDENT_42)
    assert response.status_code == 422
    assert any(issue["code"] == "COURSE_ALREADY_COMPLETED" for issue in response.json()["details"])
    assert client.delete(f"/api/v1/deanery-documents/{document_id}", headers=AUTH_STUDENT_42).status_code == 204
    response = client.post("/api/v1/plans/validate", json=body, headers=AUTH_STUDENT_42)
    assert all(issue["code"] != "COURSE_ALREADY_COMPLETED" for issue in response.json()["errors"])


@pytest.fixture
def clean_student_42_records():
    """Забезпечує чистий стан студента 42 перед і після тесту."""
    with session_factory()() as db:
        db.execute(delete(AcademicRecord).where(AcademicRecord.student_id == 42))
        # Видаляємо всі плани, крім початкових з seed (id 1, 2)
        db.execute(delete(PlanItem).where(PlanItem.plan_id.notin_([1, 2])))
        db.execute(delete(IndividualPlan).where(IndividualPlan.id.notin_([1, 2, 3])))
        # Скидаємо початковий план 2 в DRAFT або відновлюємо його
        p2 = db.get(IndividualPlan, 2)
        if p2:
            p2.status = db_enums.PlanStatus.SUBMITTED
        db.commit()

    yield 42

    with session_factory()() as db:
        db.execute(delete(AcademicRecord).where(AcademicRecord.student_id == 42))
        db.execute(delete(PlanItem).where(PlanItem.plan_id.notin_([1, 2])))
        db.execute(delete(IndividualPlan).where(IndividualPlan.id.notin_([1, 2, 3])))
        p2 = db.get(IndividualPlan, 2)
        if p2:
            p2.status = db_enums.PlanStatus.SUBMITTED
        db.commit()


def test_reproduced_audit_scenario_240_credits_and_25_free_rejected(clean_student_42_records):
    """
    Аудит локального main (a3ced83):
    Студент із 240 кредитами в AcademicRecord (із них 25 вільного вибору)
    НЕ повинен мати змоги створити (201) або подати (200) план на 8 кредитів (із них 3 вільного вибору).
    """
    student_id = clean_student_42_records

    with session_factory()() as db:
        # Прибираємо план 2 у DRAFT, щоб перевірити суто AcademicRecord
        p2 = db.get(IndividualPlan, 2)
        if p2:
            p2.status = db_enums.PlanStatus.DRAFT

        # 215 кредитів профорієнтовних + 25 вільного вибору = 240 сумарно
        _add_record(db, student_id, "Історія профорієнтовні", 215.0, db_enums.AcademicCategory.PROFESSIONAL)
        _add_record(db, student_id, "Історія вільний вибір", 25.0, db_enums.AcademicCategory.FREE_CHOICE)
        db.commit()

    candidate_plan = {
        "academic_year": YEAR,
        "course": 2,
        "items": [
            {"course_id": 101, "title": "Функціональне програмування", "trimester": 1, "credits": 5.0},
            {
                "course_id": 205,
                "title": "Основи криптографії",
                "trimester": 2,
                "credits": 3.0,
                "is_free_elective": True,
            },
        ],
    }

    # 1. Спроба створити план (POST /plans) повинна повертати 422 VALIDATION_ERROR
    create_res = client.post("/api/v1/plans", json=candidate_plan, headers=AUTH_STUDENT_42)
    assert create_res.status_code == 422, create_res.text
    details = create_res.json()["details"]
    assert {d["code"] for d in details} >= {"TOTAL_CREDITS_EXCEEDED", "FREE_ELECTIVE_TOTAL_EXCEEDED"}
    messages = [d["message"] for d in details]
    assert any("TOTAL_CREDITS_EXCEEDED" in m for m in messages)
    assert any("FREE_ELECTIVE_TOTAL_EXCEEDED" in m for m in messages)

    # 2. Перевірка при поданні (submit) чернетки
    # Створюємо чернетку в обхід валідації для перевірки enforce_submit_rules
    with session_factory()() as db:
        draft = IndividualPlan(
            student_id=student_id,
            academic_year=YEAR,
            course_year=2,
            status=db_enums.PlanStatus.DRAFT,
            total_credits=8.0,
            items=[
                PlanItem(
                    course_id=101, trimester=db_enums.Trimester.AUTUMN, category=db_enums.PlanItemCategory.PROFESSIONAL
                ),
                PlanItem(
                    course_id=205, trimester=db_enums.Trimester.SPRING, category=db_enums.PlanItemCategory.FREE_CHOICE
                ),
            ],
        )
        db.add(draft)
        db.commit()
        draft_id = draft.id

    try:
        submit_res = client.post(f"/api/v1/plans/{draft_id}/submit", headers=AUTH_STUDENT_42)
        assert submit_res.status_code == 422, submit_res.text
        submit_details = submit_res.json()["details"]
        assert {d["code"] for d in submit_details} >= {"TOTAL_CREDITS_EXCEEDED", "FREE_ELECTIVE_TOTAL_EXCEEDED"}
        submit_messages = [d["message"] for d in submit_details]
        assert any("TOTAL_CREDITS_EXCEEDED" in m for m in submit_messages)
        assert any("FREE_ELECTIVE_TOTAL_EXCEEDED" in m for m in submit_messages)
    finally:
        with session_factory()() as db:
            db.execute(delete(PlanItem).where(PlanItem.plan_id == draft_id))
            db.execute(delete(IndividualPlan).where(IndividualPlan.id == draft_id))
            db.commit()


@pytest.mark.parametrize("total_with_document", [240, 241])
def test_program_limit_includes_deanery_credits(
    clean_student_42_records, verified_deanery_document, total_with_document
):
    """Чотири нормативні кредити впливають на ліміт і потрапляють до профілю після подання."""
    student_id = clean_student_42_records

    with session_factory()() as db:
        p2 = db.get(IndividualPlan, 2)
        if p2:
            p2.status = db_enums.PlanStatus.DRAFT

        _add_record(db, student_id, "Історія проф", total_with_document - 34, db_enums.AcademicCategory.PROFESSIONAL)
        _add_record(db, student_id, "Історія вільний", 22.0, db_enums.AcademicCategory.FREE_CHOICE)
        db.commit()

    # 8 вибіркових кредитів, з яких 3 вільного вибору
    candidate_plan = {
        "academic_year": YEAR,
        "course": 2,
        "items": [
            {"course_id": 101, "title": "Функціональне програмування", "trimester": 1, "credits": 5.0},
            {
                "course_id": 205,
                "title": "Основи криптографії",
                "trimester": 2,
                "credits": 3.0,
                "is_free_elective": True,
            },
        ],
    }

    create_res = client.post("/api/v1/plans", json=candidate_plan, headers=AUTH_STUDENT_42)
    assert create_res.status_code == 201, create_res.text
    created_id = create_res.json()["id"]

    try:
        document_id = verified_deanery_document(YEAR, student_id)
        headers = AUTH_STUDENT_42
        validation = client.post("/api/v1/plans/validate", json=candidate_plan, headers=headers)
        assert validation.status_code == 200, validation.text
        data = validation.json()
        assert data["summary"]["total_credits_used_all_years"] == total_with_document
        assert data["summary"]["free_elective_used_all_years"] == 25
        assert ("TOTAL_CREDITS_EXCEEDED" in {issue["code"] for issue in data["errors"]}) == (total_with_document > 240)

        if total_with_document > 240:
            for response in (
                client.post("/api/v1/plans", json=candidate_plan, headers=headers),
                client.put(f"/api/v1/plans/{created_id}", json=candidate_plan, headers=headers),
                client.post(f"/api/v1/plans/{created_id}/submit", headers=headers),
            ):
                assert response.status_code == 422, response.text
                assert "TOTAL_CREDITS_EXCEEDED" in response.text
        else:
            submit = client.post(f"/api/v1/plans/{created_id}/submit", headers=headers)
            assert submit.status_code == 200, submit.text
            assert submit.json()["deanery_document_id"] == document_id
            before = client.get("/api/v1/me", headers=headers).json()["student"]["credits"]
            assert before["total_used"] == 240
            with session_factory()() as db:
                doc = db.get(DeaneryPlanDocument, document_id)
                entry = doc.normative_courses[0]
                record = _add_record(
                    db, student_id, entry.raw_title, entry.credits, db_enums.AcademicCategory.NORMATIVE, entry.course_id
                )
                record.academic_year = YEAR
                record.trimester = entry.trimester
                db.commit()
            after = client.get("/api/v1/me", headers=headers).json()["student"]["credits"]
            assert after["total_used"] == 240
            assert after["free_choice_used"] == 25
    finally:
        with session_factory()() as db:
            db.execute(delete(PlanItem).where(PlanItem.plan_id == created_id))
            db.execute(delete(IndividualPlan).where(IndividualPlan.id == created_id))
            db.commit()


def test_boundary_exceeded_by_one_credit_rejected(clean_student_42_records):
    """Перевищення лімітів навіть на 1 кредит (241 або 26) відхиляється 422."""
    student_id = clean_student_42_records

    with session_factory()() as db:
        p2 = db.get(IndividualPlan, 2)
        if p2:
            p2.status = db_enums.PlanStatus.DRAFT

        _add_record(db, student_id, "Історія проф", 210.0, db_enums.AcademicCategory.PROFESSIONAL)
        _add_record(db, student_id, "Історія вільний", 23.0, db_enums.AcademicCategory.FREE_CHOICE)
        db.commit()

    # 23 + 3 = 26 > 25 (вільний вибір перевищено на 1)
    plan_free_exceeded = {
        "academic_year": YEAR,
        "course": 2,
        "items": [
            {"course_id": 101, "title": "Функціональне програмування", "trimester": 1, "credits": 5.0},
            {
                "course_id": 205,
                "title": "Основи криптографії",
                "trimester": 2,
                "credits": 3.0,
                "is_free_elective": True,
            },
        ],
    }
    res = client.post("/api/v1/plans", json=plan_free_exceeded, headers=AUTH_STUDENT_42)
    assert res.status_code == 422
    assert any("FREE_ELECTIVE_TOTAL_EXCEEDED" in d["message"] for d in res.json()["details"])


def test_deduplication_between_approved_plan_and_history():
    """Дисципліна, яка вже потрапила з approved-плану в AcademicRecord, не подвоюється."""
    with session_factory()() as db:
        student_id = _create_isolated_student(db, "dedup-test", "dedup@example.test")
        c101 = db.get(Course, 101)
        c205 = db.get(Course, 205)

        # 1. Створюємо затверджений план
        approved_plan = IndividualPlan(
            student_id=student_id,
            academic_year=2024,
            course_year=2,
            status=db_enums.PlanStatus.APPROVED,
            total_credits=8.0,
            items=[
                PlanItem(
                    course_id=c101.id,
                    trimester=db_enums.Trimester.AUTUMN,
                    category=db_enums.PlanItemCategory.PROFESSIONAL,
                ),
                PlanItem(
                    course_id=c205.id,
                    trimester=db_enums.Trimester.SPRING,
                    category=db_enums.PlanItemCategory.FREE_CHOICE,
                ),
            ],
        )
        db.add(approved_plan)
        db.flush()

        # 2. Ті самі дисципліни внесено в історію
        _add_record(db, student_id, c101.title, c101.credits, db_enums.AcademicCategory.PROFESSIONAL, course_id=c101.id)
        _add_record(db, student_id, c205.title, c205.credits, db_enums.AcademicCategory.FREE_CHOICE, course_id=c205.id)
        db.commit()

        # 3. Перевіряємо підсумки
        summary = get_student_credit_summary(db, student_id)
        # Має бути 8.0, а не 16.0
        assert summary.history_total == 8.0
        assert summary.committed_plans_total == 0.0
        assert summary.total_used == 8.0
        assert summary.free_choice_used == 3.0

        # Очищуємо тестового студента
        db.execute(delete(PlanItem).where(PlanItem.plan_id == approved_plan.id))
        db.execute(delete(IndividualPlan).where(IndividualPlan.id == approved_plan.id))
        db.execute(delete(AcademicRecord).where(AcademicRecord.student_id == student_id))
        db.execute(delete(User).where(User.id == student_id))
        db.commit()


def test_approved_plan_unrecorded_items_are_counted():
    """Дисципліни з approved-плану, яких ще немає в AcademicRecord, коректно враховуються."""
    with session_factory()() as db:
        student_id = _create_isolated_student(db, "unrec-test", "unrec@example.test")
        c101 = db.get(Course, 101)
        c102 = db.get(Course, 102)

        approved_plan = IndividualPlan(
            student_id=student_id,
            academic_year=2024,
            course_year=2,
            status=db_enums.PlanStatus.APPROVED,
            total_credits=9.0,
            items=[
                PlanItem(
                    course_id=c101.id,
                    trimester=db_enums.Trimester.AUTUMN,
                    category=db_enums.PlanItemCategory.PROFESSIONAL,
                ),
                PlanItem(
                    course_id=c102.id,
                    trimester=db_enums.Trimester.SPRING,
                    category=db_enums.PlanItemCategory.FREE_CHOICE,
                ),
            ],
        )
        db.add(approved_plan)
        db.flush()

        # Лише c101 перенесено в AcademicRecord із затвердженого плану.
        record = _add_record(
            db, student_id, c101.title, c101.credits, db_enums.AcademicCategory.PROFESSIONAL, course_id=c101.id
        )
        record.academic_year = approved_plan.academic_year
        record.plan_id = approved_plan.id
        record.source = db_enums.RecordSource.APPROVED_PLAN
        record.verified = True
        db.commit()

        summary = get_student_credit_summary(db, student_id)
        # 5.0 з історії + 4.0 з плану (c102) = 9.0
        assert summary.history_total == 5.0
        assert summary.committed_plans_total == 4.0
        assert summary.total_used == 9.0
        assert summary.free_choice_used == 4.0

        db.execute(delete(PlanItem).where(PlanItem.plan_id == approved_plan.id))
        db.execute(delete(IndividualPlan).where(IndividualPlan.id == approved_plan.id))
        db.execute(delete(AcademicRecord).where(AcademicRecord.student_id == student_id))
        db.execute(delete(User).where(User.id == student_id))
        db.commit()


def test_drafts_do_not_reserve_credits_against_each_other(clean_student_42_records):
    """Альтернативні чернетки не резервують кредити одночасно."""

    # Створюємо першу чернетку на 18 кредитів вільного вибору
    with session_factory()() as db:
        p2 = db.get(IndividualPlan, 2)
        if p2:
            p2.status = db_enums.PlanStatus.DRAFT
        db.commit()

    candidate_plan_1 = {
        "academic_year": YEAR,
        "course": 2,
        "items": [
            {"course_id": 101, "title": "Обов'язковий", "trimester": 1, "credits": 5.0},
            {"course_id": 205, "title": "Вільний вибір 1", "trimester": 2, "credits": 3.0, "is_free_elective": True},
        ],
    }
    r1 = client.post("/api/v1/plans", json=candidate_plan_1, headers=AUTH_STUDENT_42)
    assert r1.status_code == 201
    plan_1_id = r1.json()["id"]

    # Друга чернетка на той самий рік також створюється без конфлікту з першою чернеткою
    candidate_plan_2 = {
        "academic_year": YEAR,
        "course": 2,
        "items": [
            {"course_id": 101, "title": "Обов'язковий 2", "trimester": 1, "credits": 5.0},
            {"course_id": 205, "title": "Вільний вибір 2", "trimester": 2, "credits": 3.0, "is_free_elective": True},
        ],
    }
    r2 = client.post("/api/v1/plans", json=candidate_plan_2, headers=AUTH_STUDENT_42)
    assert r2.status_code == 201
    plan_2_id = r2.json()["id"]

    with session_factory()() as db:
        db.execute(delete(PlanItem).where(PlanItem.plan_id.in_([plan_1_id, plan_2_id])))
        db.execute(delete(IndividualPlan).where(IndividualPlan.id.in_([plan_1_id, plan_2_id])))
        db.commit()


def test_updating_own_draft_does_not_double_count_itself(clean_student_42_records):
    """Редагування власної чернетки (PUT) не рахує її двічі."""
    student_id = clean_student_42_records

    with session_factory()() as db:
        free_course = db.get(Course, 102)
        old_category = free_course.program_categories
        free_course.program_categories = None
        p2 = db.get(IndividualPlan, 2)
        if p2:
            p2.status = db_enums.PlanStatus.DRAFT
        # 20 кредитів вільного вибору в історії (залишок 5)
        _add_record(db, student_id, "Історія 20", 20.0, db_enums.AcademicCategory.FREE_CHOICE)
        db.commit()

    # Створюємо чернетку на 3 кредити вільного вибору (20 + 3 = 23 <= 25)
    initial_plan = {
        "academic_year": YEAR,
        "course": 2,
        "items": [
            {"course_id": 101, "title": "Проф", "trimester": 1, "credits": 5.0},
            {"course_id": 205, "title": "Вільний", "trimester": 2, "credits": 3.0, "is_free_elective": True},
        ],
    }
    res = client.post("/api/v1/plans", json=initial_plan, headers=AUTH_STUDENT_42)
    assert res.status_code == 201
    plan_id = res.json()["id"]

    try:
        # Оновлюємо чернетку: міняємо на 4 кредити вільного вибору (20 + 4 = 24 <= 25)
        updated_plan = {
            "academic_year": YEAR,
            "course": 2,
            "items": [
                {"course_id": 101, "title": "Проф", "trimester": 1, "credits": 5.0},
                {"course_id": 102, "title": "Вільний інший", "trimester": 2, "credits": 4.0, "is_free_elective": True},
            ],
        }
        put_res = client.put(f"/api/v1/plans/{plan_id}", json=updated_plan, headers=AUTH_STUDENT_42)
        # Якби чернетка рахувалася сама проти себе, було б 20 + 3 + 4 = 27 > 25 (помилка)
        assert put_res.status_code == 200, put_res.text
        assert put_res.json()["free_elective_credits"] == 4.0
    finally:
        with session_factory()() as db:
            db.get(Course, 102).program_categories = old_category
            db.execute(delete(PlanItem).where(PlanItem.plan_id == plan_id))
            db.execute(delete(IndividualPlan).where(IndividualPlan.id == plan_id))
            db.commit()


def test_other_students_data_does_not_affect_limits():
    """Чужі плани та історія не впливають на доступні ліміти поточного студента."""
    with session_factory()() as db:
        student_a = _create_isolated_student(db, "student-a", "a@example.test")
        student_b = _create_isolated_student(db, "student-b", "b@example.test")

        # Студент А вичерпав усі 240 кредитів і 25 вільного вибору
        _add_record(db, student_a, "A проф", 215.0, db_enums.AcademicCategory.PROFESSIONAL)
        _add_record(db, student_a, "A вільний", 25.0, db_enums.AcademicCategory.FREE_CHOICE)

        # Студент B має чисту історію
        summary_b = get_student_credit_summary(db, student_b)
        assert summary_b.total_used == 0.0
        assert summary_b.free_choice_used == 0.0

        db.execute(delete(AcademicRecord).where(AcademicRecord.student_id.in_([student_a, student_b])))
        db.execute(delete(User).where(User.id.in_([student_a, student_b])))
        db.commit()


def test_plans_validate_returns_consistent_summary_and_reports_errors(clean_student_42_records):
    """POST /plans/validate повертає узгоджений підсумок та фіксує перевищення загальних лімітів."""
    student_id = clean_student_42_records

    with session_factory()() as db:
        p2 = db.get(IndividualPlan, 2)
        if p2:
            p2.status = db_enums.PlanStatus.DRAFT
        # 235 кредитів в історії
        _add_record(db, student_id, "Історія", 235.0, db_enums.AcademicCategory.PROFESSIONAL)
        db.commit()

    # План на 8 кредитів (235 + 8 = 243 > 240)
    body = {
        "academic_year": YEAR,
        "course": 2,
        "items": [
            {"course_id": 101, "title": "Проф", "trimester": 1, "credits": 5.0},
            {"course_id": 205, "title": "Вільний", "trimester": 2, "credits": 3.0, "is_free_elective": True},
        ],
    }
    res = client.post("/api/v1/plans/validate", json=body, headers=AUTH_STUDENT_42)
    assert res.status_code == 200
    data = res.json()
    assert data["valid"] is False
    codes = [e["code"] for e in data["errors"]]
    assert "TOTAL_CREDITS_EXCEEDED" in codes


def test_validation_projects_only_new_catalog_credits(clean_student_42_records):
    student_id = clean_student_42_records
    with session_factory()() as db:
        existing_plan = db.get(IndividualPlan, 2)
        existing_plan.status = db_enums.PlanStatus.DRAFT
        _add_record(db, student_id, "Зарахований вільний вибір", 3.0, db_enums.AcademicCategory.FREE_CHOICE, 205)
        db.commit()

    profile = client.get("/api/v1/me", headers=AUTH_STUDENT_42)
    assert profile.status_code == 200
    credits = profile.json()["student"]["credits"]
    response = client.post(
        "/api/v1/plans/validate",
        headers=AUTH_STUDENT_42,
        json={
            "academic_year": YEAR,
            "course": 2,
            "items": [
                {"course_id": 101, "title": "Проф", "trimester": 1, "credits": 1.0},
                {"course_id": 205, "title": "Вільний", "trimester": 2, "credits": 1.0, "is_free_elective": True},
            ],
        },
    )
    assert response.status_code == 200
    summary = response.json()["summary"]
    assert summary["total_credits"] == 8.0
    assert summary["total_credits_used_all_years"] == credits["total_used"] + 5.0
    assert summary["professional_credits_used_all_years"] == credits["professional_used"] + 5.0
    assert summary["free_elective_used_all_years"] == credits["free_choice_used"]


def test_selecting_plan_updates_next_year_projection(clean_student_42_records, verified_deanery_document):
    student_id = clean_student_42_records
    with session_factory()() as db:
        db.get(IndividualPlan, 2).status = db_enums.PlanStatus.DRAFT
        _add_record(db, student_id, "Зарахований вільний вибір", 3, db_enums.AcademicCategory.FREE_CHOICE, 205)
        db.commit()

    year = 2027
    verified_deanery_document(year)
    fp = {"course_id": 101, "title": "Функціональне програмування", "trimester": 1, "credits": 5}
    security = {"course_id": 102, "title": "Основи кібербезпеки", "trimester": 2, "credits": 4}
    drafts = []
    for item in (fp, security):
        draft = client.post("/api/v1/plans", json={"academic_year": year, "course": 2, "items": [item]})
        assert draft.status_code == 201, draft.text
        drafts.append(draft.json()["id"])

    def projection(candidate=security, course_year=3):
        response = client.post(
            "/api/v1/plans/validate",
            json={"academic_year": year + course_year - 2, "course": course_year, "items": [candidate]},
        )
        assert response.status_code == 200, response.text
        return response.json()["summary"]["total_credits_used_all_years"]

    assert projection() == 7
    selected = client.post(f"/api/v1/plans/{drafts[0]}/submit")
    assert selected.status_code == 200, selected.text
    assert selected.json()["status"] == "submitted"
    conflict = client.post(f"/api/v1/plans/{drafts[1]}/submit")
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "ACTIVE_PLAN_ALREADY_EXISTS"
    assert client.get(f"/api/v1/plans/{drafts[1]}").json()["status"] == "draft"
    assert projection() == 16

    with session_factory()() as db:
        _add_record(db, student_id, fp["title"], 5, db_enums.AcademicCategory.PROFESSIONAL, 101)
        db.commit()
    assert client.get("/api/v1/me").json()["student"]["credits"]["total_used"] == 12
    assert projection() == 16

    # Використання ШІ: Codex перевірив заміну плану другого курсу зі збереженням планів 3–4 курсів (#356).
    # Перевірка: pytest з SQLite або PostgreSQL.
    future_ids = []
    for course_year, course_id, category in [
        (3, 101, db_enums.PlanItemCategory.PROFESSIONAL),
        (4, 205, db_enums.PlanItemCategory.FREE_CHOICE),
    ]:
        future_year = year + course_year - 2
        document_id = verified_deanery_document(future_year)
        with session_factory()() as db:
            course = db.get(Course, course_id)
            future = IndividualPlan(
                student_id=student_id,
                academic_year=future_year,
                course_year=course_year,
                status=db_enums.PlanStatus.SUBMITTED,
                is_saved=True,
                deanery_document_id=document_id,
                items=[PlanItem(course_id=course.id, trimester=course.trimester, category=category)],
            )
            db.add(future)
            db.commit()
            future_ids.append(future.id)

    def future_plans():
        return [client.get(f"/api/v1/plans/{plan_id}").json() for plan_id in future_ids]

    saved_future = future_plans()
    history_before = client.get("/api/v1/me/academic-history").json()
    assert [projection(fp, course_year) for course_year in (3, 4)] == [20, 20]
    withdrawn = client.post(f"/api/v1/plans/{drafts[0]}/withdraw")
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json() == {**selected.json(), "status": "draft"}
    assert [projection(fp, course_year) for course_year in (3, 4)] == [16, 16]
    assert client.get("/api/v1/me").json()["student"]["credits"]["total_used"] == 16

    repeat = client.post(f"/api/v1/plans/{drafts[0]}/withdraw")
    assert repeat.status_code == 409
    assert repeat.json()["code"] == "PLAN_NOT_WITHDRAWABLE"
    assert projection(fp) == 16
    edited = client.put(
        f"/api/v1/plans/{drafts[0]}", json={"academic_year": year, "course": 2, "items": [security]}
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["id"] == drafts[0]

    replacement = client.post(f"/api/v1/plans/{drafts[1]}/submit")
    assert replacement.status_code == 200, replacement.text
    assert replacement.json()["status"] == "submitted"
    assert [projection(fp, course_year) for course_year in (3, 4)] == [24, 24]
    assert client.get("/api/v1/me").json()["student"]["credits"]["total_used"] == 24
    assert future_plans() == saved_future
    assert client.get("/api/v1/me/academic-history").json() == history_before
    saved = client.get("/api/v1/plans", params={"status": "draft"})
    assert any(plan["id"] == drafts[0] for plan in saved.json()["plans"])


def test_add_academic_history_takes_committed_plans_into_account(clean_student_42_records):
    """POST /me/academic-history враховує зобов'язання за активними планами."""

    # Переконуємось, що Plan 2 (SUBMITTED) активний і має 8 кредитів (3 з яких вільний вибір)
    with session_factory()() as db:
        p2 = db.get(IndividualPlan, 2)
        assert p2 is not None
        p2.status = db_enums.PlanStatus.SUBMITTED
        db.commit()

    # Спроба додати 235 кредитів в історію (235 + 8 = 243 > 240)
    # Кожна дисципліна має обмеження credits <= 30, тому розбиваємо на 8 дисциплін (7*30 + 25 = 235)
    payload_total = {
        "records": [
            {
                "academic_year": 2024,
                "course_year": 1,
                "title": f"Велика дисципліна {i}",
                "credits": 30.0 if i < 7 else 25.0,
                "trimester": 1,
                "category": "professional",
            }
            for i in range(8)
        ]
    }
    res = client.post("/api/v1/me/academic-history", json=payload_total, headers=AUTH_STUDENT_42)
    assert res.status_code == 422
    assert "TOTAL_CREDITS_EXCEEDED" in {d.get("code") for d in res.json()["details"]}
    assert any("TOTAL_CREDITS_EXCEEDED" in d["message"] for d in res.json()["details"])

    # Спроба додати 23 кредити вільного вибору (23 + 3 = 26 > 25)
    payload_free = {
        "records": [
            {
                "academic_year": 2024,
                "course_year": 1,
                "title": "Вільний вибір перебір",
                "credits": 23.0,
                "trimester": 1,
                "category": "free_choice",
            }
        ]
    }
    res_free = client.post("/api/v1/me/academic-history", json=payload_free, headers=AUTH_STUDENT_42)
    assert res_free.status_code == 422
    assert any("FREE_ELECTIVE_LIMIT_EXCEEDED" in d["message"] for d in res_free.json()["details"])
