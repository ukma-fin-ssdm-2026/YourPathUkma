# Використання ШІ: Codex додав перевірку серверної категорії дисципліни; перевірка: pytest.
from types import SimpleNamespace

from src.ai.validation import is_free_choice


def test_category_uses_selected_directions_not_llm_value():
    course = SimpleNamespace(directions=[SimpleNamespace(id=4), SimpleNamespace(id=9)])
    assert not is_free_choice(course, [9])
    assert is_free_choice(course, [3])
    assert is_free_choice(course, [])


def test_complete_plan_rejects_duplicate_courses():
    import pytest

    from src.ai.validation import validate_ai_items
    from src.db.enums import Trimester
    from src.db.models.catalog import Course
    from src.db.session import session_factory

    with session_factory()() as db:
        course = db.get(Course, 101)
        ctx = SimpleNamespace(
            direction_ids=[3],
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
    import pytest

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
            courses = {cid: db.get(Course, cid) for cid in [101, 102]}
            ctx = SimpleNamespace(
                direction_ids=[3],
                include_free_electives=True,
                student_course_year=3,
                history_professional_ids=[],
                history_free_choice_ids=[],
                excluded_course_ids=[],
                normative_course_ids=[],
                load_levels={},
            )
            items = [SimpleNamespace(course_id=101, trimester=1), SimpleNamespace(course_id=102, trimester=2)]
            with pytest.raises(ValueError):
                validate_ai_items(db, SimpleNamespace(student_id=7, academic_year=2029), ctx, items, courses)
    finally:
        with session_factory()() as db:
            db.delete(db.get(AcademicRecord, record_id))
            db.commit()
