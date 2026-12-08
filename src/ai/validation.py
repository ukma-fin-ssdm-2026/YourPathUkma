"""Shared validation support for AI-generated plans.

Використання ШІ: Codex додав серверне визначення категорії; перевірка: pytest.
Використання ШІ: Codex зберіг коди порушень при редагуванні AI-чернетки; перевірка: pytest.
"""

from ..db.enums import AcademicCategory
from ..services.course_classification import credit_category


def validate_ai_items(db, generation, ctx, items, course_map, exclude_plan_id=None):
    """Run constructor and workload rules on a complete candidate plan."""
    from types import SimpleNamespace

    from ..api.common import ApiError
    from ..api.plan_checks import _to_details, enforce_plan_rules, lock_student_for_credits
    from ..api.routes.plans import PlanItem, _check_catalog
    from ..services.plan_workload import evaluate_plan_workload, semester_credits

    lock_student_for_credits(db, generation.student_id)
    already_taken = set(ctx.history_professional_ids) | set(ctx.history_free_choice_ids)
    blocked = set(ctx.excluded_course_ids) | set(ctx.normative_course_ids) | already_taken
    normalized = []
    for item in items:
        course = course_map[item.course_id]
        if item.course_id in blocked:
            raise ValueError("Дисципліна недоступна через викладача, нормативний план або історію")
        if course.recommended_year > ctx.student_course_year:
            raise ValueError("Дисципліна недоступна для курсу студента")
        category = credit_category(course, ctx.student_specialty)
        if category == AcademicCategory.NORMATIVE:
            raise ValueError("Дисципліна обов’язкова за освітньою програмою")
        free = category == AcademicCategory.FREE_CHOICE
        if free and not ctx.include_free_electives:
            raise ValueError("Вільний вибір вимкнено в побажаннях")
        credits = semester_credits(course, item.trimester)
        if credits is None:
            raise ValueError("Не визначено кредити семестру дисципліни")
        normalized.append(
            PlanItem(
                course_id=course.id,
                title=course.title,
                credits=credits,
                trimester=item.trimester,
                is_free_elective=free,
                ai_explanation=getattr(item, "ai_explanation", None),
            )
        )
    try:
        courses = _check_catalog(db, normalized)
        payload = SimpleNamespace(
            academic_year=generation.academic_year,
            course=ctx.student_course_year,
            items=normalized,
            model_fields_set=set(),
        )
        enforce_plan_rules(db, generation.student_id, payload, courses, exclude_plan_id=exclude_plan_id)
    except ApiError as exc:
        if exclude_plan_id is not None:
            raise
        raise ValueError("План не відповідає правилам конструктора") from exc
    # Обраний студентом рівень це стеля годин; на 4 курсі рівні розраховує сервер
    levels = None if ctx.student_course_year == 4 else ctx.load_levels
    workload = evaluate_plan_workload(db, generation.student_id, generation.academic_year, normalized, levels)
    if workload.errors:
        if exclude_plan_id is not None:
            raise ApiError(422, "VALIDATION_ERROR", "План порушує правила навантаження", _to_details(workload.errors))
        raise ValueError("; ".join(error.message for error in workload.errors))
    return normalized
