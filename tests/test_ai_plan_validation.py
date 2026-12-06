# Використання ШІ: Codex додав перевірку серверної категорії дисципліни; перевірка: pytest.
# Для #289 Codex перевірив відсутні прив’язки, кілька напрямків та пріоритет нормативної категорії.
from types import SimpleNamespace

import pytest

from src.db.enums import AcademicCategory, CourseKind
from src.services.course_classification import credit_category


def test_category_uses_program_independently_of_direction_tags():
    course = SimpleNamespace(
        kind=CourseKind.ELECTIVE,
        directions=[SimpleNamespace(id=9), SimpleNamespace(id=12)],
        legacy_professional=True,
        program_categories=[{"name": "Комп’ютерні науки", "type": "Професійно-орієнтована"}],
    )
    assert credit_category(course, "Комп’ютерні науки") == AcademicCategory.PROFESSIONAL
    assert credit_category(course, "Історія") == AcademicCategory.FREE_CHOICE
    assert credit_category(course, None) == AcademicCategory.FREE_CHOICE
    course.directions = []
    assert credit_category(course, "Комп’ютерні науки") == AcademicCategory.PROFESSIONAL


@pytest.mark.parametrize("program_categories", [None, []])
def test_course_without_program_binding_is_free_choice(program_categories):
    course = SimpleNamespace(kind=CourseKind.ELECTIVE, program_categories=program_categories, legacy_professional=True)
    assert credit_category(course, "Комп’ютерні науки") == AcademicCategory.FREE_CHOICE


def test_normative_category_takes_precedence():
    course = SimpleNamespace(
        kind=CourseKind.ELECTIVE,
        program_categories=[
            {"name": "Комп'ютерні науки", "type": "Професійно-орієнтована"},
            {"name": "Комп’ютерні науки", "type": "Обов’язкова"},
        ],
    )
    assert credit_category(course, "Комп’ютерні науки") == AcademicCategory.NORMATIVE
    course.kind = CourseKind.NORMATIVE
    assert credit_category(course, None) == AcademicCategory.NORMATIVE


def test_complete_plan_rejects_duplicate_courses():
    from src.ai.validation import validate_ai_items
    from src.db.enums import Trimester
    from src.db.models.catalog import Course
    from src.db.session import session_factory

    with session_factory()() as db:
        course = db.get(Course, 101)
        ctx = SimpleNamespace(
            student_specialty="Інженерія програмного забезпечення",
            include_free_electives=True,
            student_course_year=3,
            history_professional_ids=[],
            history_free_choice_ids=[],
            excluded_course_ids=[],
            normative_course_ids=[],
            load_levels={"autumn": "medium"},
        )
        item = SimpleNamespace(course_id=course.id, trimester=Trimester.AUTUMN.number)
        with pytest.raises(ValueError):
            validate_ai_items(db, SimpleNamespace(student_id=42, academic_year=2029), ctx, [item, item], {101: course})


def test_combined_free_choice_credits_use_server_category():
    from src.ai.validation import validate_ai_items
    from src.db import enums
    from src.db.models.catalog import Course
    from src.db.models.history import AcademicRecord
    from src.db.session import session_factory

    with session_factory()() as db:
        record = AcademicRecord(
            student_id=7,
            academic_year=2025,
            course_year=2,
            title="Prior free choice",
            credits=24,
            trimester=enums.Trimester.AUTUMN,
            category=enums.AcademicCategory.FREE_CHOICE,
            source=enums.RecordSource.ADMIN,
        )
        db.add(record)
        db.commit()
        record_id = record.id
    try:
        with session_factory()() as db:
            courses = {cid: db.get(Course, cid) for cid in [101, 205]}
            ctx = SimpleNamespace(
                student_specialty="Інженерія програмного забезпечення",
                include_free_electives=True,
                student_course_year=3,
                history_professional_ids=[],
                history_free_choice_ids=[],
                excluded_course_ids=[],
                normative_course_ids=[],
                load_levels={},
            )
            items = [SimpleNamespace(course_id=101, trimester=1), SimpleNamespace(course_id=205, trimester=2)]
            with pytest.raises(ValueError):
                validate_ai_items(db, SimpleNamespace(student_id=7, academic_year=2029), ctx, items, courses)
    finally:
        with session_factory()() as db:
            db.delete(db.get(AcademicRecord, record_id))
            db.commit()
