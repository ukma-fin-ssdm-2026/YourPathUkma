# Використання ШІ: Codex додав регресії відбору; перевірка: pytest.
from dataclasses import replace

import pytest
from test_ai_prompt_builder import make_course, make_ctx

from src.ai.selection import SelectionError, select_courses


def catalog(n=1700):
    return [
        make_course(i + 1, trimester=("autumn", "spring", "summer")[i % 3], direction_ids=[1] if i % 4 else [])
        for i in range(n)
    ]


def test_balanced_bounded_and_deterministic():
    ctx = make_ctx(available_courses=catalog())
    chosen = select_courses(ctx)
    assert len(chosen) == 120
    assert len({c.id for c in chosen}) == 120
    assert all(sum(c.trimester == t for c in chosen) == 40 for t in ("autumn", "spring", "summer"))
    assert [c.id for c in chosen] == [
        c.id for c in select_courses(replace(ctx, available_courses=list(reversed(catalog()))))
    ]
    for t in ("autumn", "spring", "summer"):
        assert sum(not c.direction_ids for c in chosen if c.trimester == t) >= 10


def test_exclusions_and_certificate_priority():
    ctx = make_ctx(
        available_courses=catalog(),
        excluded_course_ids=[1],
        normative_course_ids=[2],
        history_professional_ids=[3],
        history_free_choice_ids=[4],
        wants_certificate=True,
        certificate_course_ids=[1699],
    )
    ids = {c.id for c in select_courses(ctx)}
    assert not ids & {1, 2, 3, 4}
    assert 1699 in ids


def test_insufficient_catalog():
    with pytest.raises(SelectionError, match="INSUFFICIENT_COURSE_CANDIDATES"):
        select_courses(make_ctx())


def test_preferred_instructor_and_year_rank():
    courses = [make_course(i, recommended_year=4) for i in range(1, 61)]
    courses[-1] = replace(courses[-1], instructor_ids=[9])
    ctx = make_ctx(available_courses=courses, direction_ids=[], preferred_instructor_ids=[9])
    assert select_courses(ctx)[0].id == 60


def test_multisemester_is_unique_and_represents_each_season():
    courses = [
        replace(
            make_course(i),
            semester_mode="alternatives",
            semesters=[{"season": "Осінь", "credits": 3}, {"season": "Весна", "credits": 4}],
        )
        for i in range(1, 51)
    ]
    chosen = select_courses(make_ctx(available_courses=courses))
    assert len(chosen) == len({c.id for c in chosen}) == 40


def test_disabled_free_choice_keeps_unmapped_reserve():
    # Unmapped is unknown, not proof that a course is free choice.
    courses = [make_course(i, direction_ids=[] if i < 4 else [99]) for i in range(1, 8)]
    chosen = select_courses(make_ctx(available_courses=courses, include_free_electives=False))
    assert {c.id for c in chosen} == {1, 2, 3}


def test_prompt_budget_trims_descriptions_and_candidates(monkeypatch):
    import json

    from src.ai import selection
    from src.ai.prompt_builder import build_prompt_parts

    ctx = make_ctx(available_courses=[replace(c, description="Опис " * 100) for c in catalog()])
    monkeypatch.setattr(selection, "MAX_PROMPT_BYTES", 12000)
    selected = selection.prepare_context(ctx, build_prompt_parts)
    system, user = build_prompt_parts(selected)
    assert len((system + "\n\n" + user).encode()) <= 12000
    assert len(json.loads(user)["available_courses"]) < 120
    for t in selection.TRIMESTERS:
        assert sum(t in selection.seasons(c) for c in selected.available_courses) >= 3


def test_mandatory_overflow_fails():
    ctx = make_ctx(available_courses=catalog(), wants_certificate=True, certificate_course_ids=list(range(1, 150)))
    with pytest.raises(SelectionError, match="AI_CONTEXT_TOO_LARGE"):
        select_courses(ctx)


def test_non_catalog_payload_cannot_fit(monkeypatch):
    from src.ai import selection
    from src.ai.prompt_builder import build_prompt_parts

    monkeypatch.setattr(selection, "MAX_PROMPT_BYTES", 100)
    with pytest.raises(SelectionError, match="AI_CONTEXT_TOO_LARGE"):
        selection.prepare_context(make_ctx(available_courses=catalog(9)), build_prompt_parts)


def test_multisemester_candidates_are_reserved_before_autumn_fills():
    autumn = [make_course(i, direction_ids=[1]) for i in range(1, 80)]
    shared = [
        replace(
            make_course(i),
            semester_mode="alternatives",
            semesters=[{"season": "Осінь", "credits": 3}, {"season": "Весна", "credits": 4}],
        )
        for i in range(100, 103)
    ]
    result = select_courses(make_ctx(available_courses=autumn + shared))
    assert {100, 101, 102} <= {c.id for c in result}
    assert len(result) == 40
