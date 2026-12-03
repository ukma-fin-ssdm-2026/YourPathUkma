# Використання ШІ: Codex додав необов’язковий тематичний бал; перевірка: fallback-регресії pytest.
# Використання ШІ: Codex реалізував відбір кандидатів; перевірка: pytest і Ruff.
"""Deterministic, bounded catalog selection; never calls an external model."""

from dataclasses import replace

MAX_PER_TRIMESTER = 40
RESERVE_PER_TRIMESTER = 10
MAX_CANDIDATES = 120
DESCRIPTION_CHARS = 240
MAX_PROMPT_BYTES = 96 * 1024
TRIMESTERS = ("autumn", "spring", "summer")
SEASONS = {"Осінь": "autumn", "Весна": "spring", "Літо": "summer"}


class SelectionError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(f"{code}: {message}")


def seasons(course):
    if any(s.get("credits") is None or s.get("credits") <= 0 for s in course.semesters):
        return set()
    explicit = {SEASONS[s.get("season")] for s in course.semesters if s.get("season") in SEASONS}
    if len(course.semesters) > 1 and course.semester_mode == "unknown":
        return set()
    return explicit or {course.trimester}


def rank(course, ctx):
    points = 100 * len(set(course.direction_ids) & set(ctx.direction_ids))
    points += 20 * (course.recommended_year == ctx.student_course_year)
    points += 10 * bool(set(course.instructor_ids) & set(ctx.preferred_instructor_ids))
    points += round(80 * ctx.semantic_scores.get(course.id, 0.0), 6)
    return (-points, course.id)


def select_courses(ctx):
    excluded = set(
        ctx.excluded_course_ids + ctx.normative_course_ids + ctx.history_professional_ids + ctx.history_free_choice_ids
    )
    # Unknown direction mappings remain candidates; do not misclassify them as free choice.
    free_allowed = ctx.include_free_electives and ctx.history_free_choice_credits_used < 25
    eligible = {
        c.id: c
        for c in ctx.available_courses
        if c.id not in excluded
        and seasons(c)
        and (free_allowed or not c.direction_ids or bool(set(c.direction_ids) & set(ctx.direction_ids)))
    }
    ordered = sorted(eligible.values(), key=lambda c: rank(c, ctx))
    mandatory = set(ctx.certificate_course_ids) & eligible.keys() if ctx.wants_certificate else set()
    chosen = set(mandatory)
    if len(chosen) > MAX_CANDIDATES:
        raise SelectionError("AI_CONTEXT_TOO_LARGE", "Забагато обов’язкових дисциплін сертифіката.")

    def add(c):
        if len(chosen) >= MAX_CANDIDATES and c.id not in chosen:
            return
        if (
            any(sum(t in seasons(eligible[i]) for i in chosen) >= MAX_PER_TRIMESTER for t in seasons(c))
            and c.id not in chosen
        ):
            return
        chosen.add(c.id)

    # Protect minimum coverage before any trimester can consume its quota.
    for trimester in TRIMESTERS:
        pool = [c for c in ordered if trimester in seasons(c)]
        for c in pool:
            if sum(trimester in seasons(eligible[i]) for i in chosen) >= 3:
                break
            add(c)

    for trimester in TRIMESTERS:
        pool = [c for c in ordered if trimester in seasons(c)]
        if pool and len(pool) < 3:
            raise SelectionError(
                "INSUFFICIENT_COURSE_CANDIDATES", "Недостатньо дисциплін для двох альтернатив у триместрі."
            )
        required = [c for c in pool if c.id in mandatory]
        if len(required) > MAX_PER_TRIMESTER:
            raise SelectionError("AI_CONTEXT_TOO_LARGE", "Сертифікат перевищує ліміт кандидатів триместру.")

        matching = [c for c in pool if set(c.direction_ids) & set(ctx.direction_ids)]
        others = [c for c in pool if c not in matching]
        # Reserve ten slots for other candidates before filling remaining capacity.
        for c in others[:RESERVE_PER_TRIMESTER] if ctx.direction_ids else []:
            add(c)
        for c in matching + others:
            add(c)
    if not chosen:
        raise SelectionError("INSUFFICIENT_COURSE_CANDIDATES", "Немає доступних дисциплін для генерації.")
    result = [
        replace(c, description=" ".join(c.description.split())[:DESCRIPTION_CHARS]) for c in ordered if c.id in chosen
    ]
    for t in TRIMESTERS:
        if any(t in seasons(c) for c in ordered) and sum(t in seasons(c) for c in result) < 3:
            raise SelectionError("INSUFFICIENT_COURSE_CANDIDATES", "Недостатньо кандидатів після відбору.")
    return result


def prepare_context(ctx, render):
    selected = replace(ctx, available_courses=select_courses(ctx))
    mandatory = set(ctx.certificate_course_ids) if ctx.wants_certificate else set()

    def size():
        system, user = render(selected)
        return len((system + "\n\n" + user).encode("utf-8"))

    if size() > MAX_PROMPT_BYTES:
        selected.available_courses = [replace(c, description="") for c in selected.available_courses]
    while size() > MAX_PROMPT_BYTES:
        removable = [
            c
            for c in reversed(selected.available_courses)
            if c.id not in mandatory
            and all(sum(t in seasons(x) for x in selected.available_courses) > 3 for t in seasons(c))
        ]
        if not removable:
            raise SelectionError("AI_CONTEXT_TOO_LARGE", "Контекст перевищує допустимий розмір.")
        selected.available_courses.remove(removable[0])
    return selected
