"""
Обраний студентом рівень навантаження є стелею годин на тиждень (низьке < 20, середнє < 23, високе ≤ 25).

Фактичні години вибраних і нормативних дисциплін не можуть її перевищувати: LOAD_LEVEL_EXCEEDED на validate
і подання. Збереження чернетки не блокується. На 4 курсі рівні розраховує сервер, тож стелі немає.

Використання ШІ: файл створено за допомогою Claude Code. Перевірка: pytest на SQLite, ruff.
"""

import pytest
from test_weekly_workload import course, document
from test_workload_api import api, classify_as_professional, payload  # noqa: F401  (фікстура api)

from src.db.models.users import StudentProfile


def plan_body(db, code, hours, level, normative_hours=0):
    elective = course(db, code, hours=hours)
    classify_as_professional(db, elective)
    if normative_hours:
        normative = course(db, f"{code}-norm", hours=normative_hours)
        document(db, [(normative, 4)])
    body = payload(elective)
    body["load_levels"] = {"autumn": level, "spring": "medium", "summer": "medium"}
    return body


def errors_of(client, body):
    data = client.post("/api/v1/plans/validate", json=body).json()
    return {e["code"]: e for e in data["errors"]}


@pytest.mark.parametrize(
    "level, hours, exceeded",
    [
        ("low", 19.9, False),
        ("low", 20, True),  # 20 год це вже середнє
        ("medium", 22.9, False),
        ("medium", 23, True),  # 23 год це вже високе
        ("high", 25, False),
    ],
)
def test_chosen_level_is_the_hours_ceiling(api, level, hours, exceeded):  # noqa: F811
    client, db = api
    errors = errors_of(client, plan_body(db, f"ceil-{level}-{hours}", hours, level))
    assert ("LOAD_LEVEL_EXCEEDED" in errors) == exceeded


def test_high_level_still_cannot_exceed_25_hours(api):  # noqa: F811
    client, db = api
    errors = errors_of(client, plan_body(db, "ceil-high-over", 25.1, "high"))
    assert "WEEKLY_LOAD_EXCEEDED" in errors and "LOAD_LEVEL_EXCEEDED" not in errors


def test_normative_hours_count_towards_the_ceiling(api):  # noqa: F811
    client, db = api
    # 4 год вибіркової + 16 год нормативних = 20 год: «низьке» перевищено через нормативні
    body = plan_body(db, "ceil-norm", 4, "low", normative_hours=16)
    errors = errors_of(client, body)
    assert "LOAD_LEVEL_EXCEEDED" in errors
    assert "нормативними" in errors["LOAD_LEVEL_EXCEEDED"]["message"]
    assert errors["LOAD_LEVEL_EXCEEDED"]["field"] == "load_levels.autumn"


def test_level_applies_per_trimester(api):  # noqa: F811
    client, db = api
    body = plan_body(db, "ceil-per-tri", 21, "high")  # осінь високе, весна й літо середнє без дисциплін
    assert "LOAD_LEVEL_EXCEEDED" not in errors_of(client, body)


def test_submit_blocks_a_level_the_courses_exceed_but_saving_does_not(api):  # noqa: F811
    client, db = api
    body = plan_body(db, "ceil-submit", 21, "low")
    draft = client.post("/api/v1/plans", json=body)
    assert draft.status_code == 201, draft.text  # чернетку зберегти можна
    response = client.post(f"/api/v1/plans/{draft.json()['id']}/submit")
    assert response.status_code == 422
    assert "LOAD_LEVEL_EXCEEDED" in response.text


def test_fourth_year_levels_are_computed_by_the_server_not_a_ceiling(api):  # noqa: F811
    client, db = api
    db.get(StudentProfile, 42).course_year = 4
    body = plan_body(db, "ceil-4th", 21, "low")
    body["course"] = 4
    del body["load_levels"]
    assert "LOAD_LEVEL_EXCEEDED" not in errors_of(client, body)


def ai_context(level, specialty):
    from types import SimpleNamespace

    return SimpleNamespace(
        student_specialty=specialty,
        include_free_electives=True,
        student_course_year=3,
        history_professional_ids=[],
        history_free_choice_ids=[],
        excluded_course_ids=[],
        normative_course_ids=[],
        load_levels={"autumn": level, "spring": "medium", "summer": "medium"},
    )


@pytest.mark.parametrize("level, hours, accepted", [("low", 19.5, True), ("low", 21, False), ("medium", 22.5, True)])
def test_ai_plan_never_exceeds_the_chosen_level(api, level, hours, accepted):  # noqa: F811
    """AI-відповідь, що перевищує обраний рівень, відхиляється (і генерація повторюється) як і інші порушення."""
    from types import SimpleNamespace

    from src.ai.validation import validate_ai_items

    _, db = api
    chosen = course(db, f"ai-ceil-{level}-{hours}", hours=hours)
    classify_as_professional(db, chosen)
    item = SimpleNamespace(course_id=chosen.id, trimester=1)
    generation = SimpleNamespace(student_id=42, academic_year=2029)
    specialty = db.get(StudentProfile, 42).specialty
    if accepted:
        assert validate_ai_items(db, generation, ai_context(level, specialty), [item], {chosen.id: chosen})
    else:
        with pytest.raises(ValueError, match="навантаження"):
            validate_ai_items(db, generation, ai_context(level, specialty), [item], {chosen.id: chosen})
