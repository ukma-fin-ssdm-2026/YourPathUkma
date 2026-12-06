# Використання ШІ: Codex додав нормативне навантаження та власну історію; перевірка: pytest.
# Використання ШІ: Codex додав читання знімка побажань; перевірка: pytest.
# Використання ШІ: Codex додав опціональні кешовані semantic scores; перевірка: pytest.
# Використання ШІ: Codex об’єднав промпт воркера та додав бажаних викладачів; перевірка: pytest.
# Використання ШІ: Codex доповнив облік годин і кредитів #291; перевірка: pytest і лінтери.
"""
Побудова анонімізованого промпту для LLM AI-рекомендацій (FR-005, SEC-001, AGENTS.md §5).

КРИТИЧНО:
- Імена небажаних викладачів у промпт НЕ включаються — тільки course_id для виключення (R1).
- Дані інших студентів у промпт НЕ включаються (AGENTS.md §5).
- AI/ML-модуль має read-only доступ до БД.

Використання ШІ: файл створено за допомогою Antigravity (Claude Sonnet 4.6, Google DeepMind)
за requirements.md (FR-005, SEC-001), AGENTS.md §5 та існуючими моделями БД.
Перевірено: pytest tests/test_ai_prompt_builder.py, ruff check src/ai/prompt_builder.py.
Використання ШІ: автоматичний розрахунок load_levels для 4 курсу за залишком до 240 кредитів (FR-003, #292)
додано за допомогою Antigravity (Gemini 2.5 Pro). Перевірка: pytest, ruff.
Використання ШІ: інтеграція сертифікатних програм у промпт AI (FR-013) через Antigravity (Gemini 2.5 Pro).
Перевірка: pytest, ruff.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..api.plan_checks import normative_course_ids as fetch_normative_course_ids
from ..db import enums as db_enums
from ..db.models.catalog import CertificateProgram, Course, Direction
from ..db.models.plans import IndividualPlan
from ..db.models.preferences import PlanPreferences
from ..db.models.users import StudentProfile
from ..services.academic_history import load_completed_history
from ..services.course_classification import credit_category
from ..services.plan_rules import FREE_ELECTIVE_LIMIT

logger = logging.getLogger(__name__)


@dataclass
class CourseContext:
    """Дані про дисципліну для промпту (анонімізовано: без імен викладачів)."""

    id: int
    title: str
    description: str
    credits: float
    trimester: str  # "autumn" | "spring" | "summer"
    recommended_year: int
    direction_ids: list[int]
    instructor_ids: list[int]  # для серверної фільтрації небажаних (не передається в LLM як текст)
    semesters: list = field(default_factory=list)
    semester_mode: str = "unknown"
    is_free_elective: bool | None = None


@dataclass
class PromptContext:
    """Повний контекст для побудови промпту."""

    student_course_year: int
    student_specialty: Optional[str]
    academic_year: int
    direction_ids: list[int]
    direction_names: list[str]
    include_free_electives: bool
    wants_certificate: bool
    certificate_program_id: Optional[int]
    load_levels: dict[str, str]  # {"autumn": "medium", ...}
    # Каталог вибіркових (вже відфільтровано: лише ELECTIVE + PUBLISHED)
    available_courses: list[CourseContext]
    # Курси, виключені через небажаних викладачів (FR-005)
    excluded_course_ids: list[int]
    # Нормативні дисципліни деканату поточного року (виключаються зі слотів)
    normative_course_ids: list[int]
    # Академічна історія студента (пройдені course_id за категоріями)
    history_professional_ids: list[int]
    history_free_choice_ids: list[int]
    history_free_choice_credits_used: float
    # Плани попередніх років (AI-генеровані або ручні, без даних інших студентів)
    past_plan_course_ids: list[int]
    normative_load: dict = field(default_factory=dict)
    semantic_scores: dict[int, float] = field(default_factory=dict)
    preferred_instructor_ids: list[int] = field(default_factory=list)
    certificate_program_name: Optional[str] = None
    certificate_course_ids: list[int] = field(default_factory=list)


def build_context(
    db: Session, student_id: int, academic_year: int, preferences_snapshot: Optional[dict] = None
) -> PromptContext:
    """
    Збирає read-only контекст для побудови промпту.
    Небажані викладачі → excluded_course_ids (не передаються як імена в LLM).
    """
    # --- Профіль студента ---
    profile = db.get(StudentProfile, student_id)
    course_year = profile.course_year if profile else 2
    specialty = profile.specialty if profile else None

    # --- Побажання ---
    prefs: Optional[PlanPreferences] = db.scalar(
        select(PlanPreferences).where(
            PlanPreferences.student_id == student_id,
            PlanPreferences.academic_year == academic_year,
        )
    )

    direction_ids: list[int] = []
    direction_names: list[str] = []
    load_levels: dict[str, str] = {"autumn": "medium", "spring": "medium", "summer": "medium"}
    unwanted_instructor_ids: list[int] = []
    include_free_electives = True
    wants_certificate = False
    certificate_program_id = None

    if preferences_snapshot is not None:
        direction_ids = preferences_snapshot["direction_ids"]
        load_levels = preferences_snapshot["load_levels"]
        unwanted_instructor_ids = preferences_snapshot["unwanted_instructor_ids"]
        include_free_electives = preferences_snapshot["include_free_electives"]
        wants_certificate = preferences_snapshot["wants_certificate"]
        certificate_program_id = preferences_snapshot["certificate_program_id"]
    elif prefs:
        direction_ids = [pd.direction_id for pd in prefs.directions]
        load_levels = {tl.trimester.value: tl.load_level.value for tl in prefs.trimester_loads}
        unwanted_instructor_ids = [
            ip.instructor_id
            for ip in prefs.instructor_preferences
            if ip.kind == db_enums.InstructorPreferenceKind.UNWANTED
        ]
        include_free_electives = prefs.include_free_electives
        wants_certificate = prefs.wants_certificate
        certificate_program_id = prefs.certificate_program_id
    elif profile and profile.course_year == 4:
        try:
            from ..services.load_levels import calculate_auto_load_levels

            auto_res = calculate_auto_load_levels(db, student_id, academic_year)
            load_levels = {
                "autumn": auto_res.autumn_level,
                "spring": auto_res.spring_level,
                "summer": auto_res.summer_level,
            }
        except Exception as exc:
            logger.warning("Failed to calculate auto load levels for prompt: %s", exc)

    # Назви напрямків
    if direction_ids:
        directions = db.scalars(select(Direction).where(Direction.id.in_(direction_ids))).all()
        direction_names = [d.name for d in directions]

    # --- Каталог вибіркових (read-only) ---
    all_elective_courses = db.scalars(
        select(Course).where(
            Course.kind == db_enums.CourseKind.ELECTIVE,
            Course.publication_status == db_enums.PublicationStatus.PUBLISHED,
        )
    ).all()

    # Визначаємо course_id для виключення через небажаних викладачів (FR-005)
    excluded_course_ids: list[int] = []
    course_contexts: list[CourseContext] = []

    for course in all_elective_courses:
        category = credit_category(course, profile.specialty if profile else None)
        if category == db_enums.AcademicCategory.NORMATIVE:
            excluded_course_ids.append(course.id)
            continue
        instructor_ids = [ci.instructor_id for ci in course.course_instructors]
        course_contexts.append(
            CourseContext(
                id=course.id,
                title=course.title,
                description=course.description[:500] if course.description else "",
                credits=course.credits,
                semesters=course.semesters,
                semester_mode=course.semester_mode,
                trimester=course.trimester.value,
                recommended_year=course.recommended_year,
                direction_ids=[d.id for d in course.directions],
                is_free_elective=category == db_enums.AcademicCategory.FREE_CHOICE,
                instructor_ids=instructor_ids,
            )
        )
        # Якщо хоч один викладач небажаний — виключаємо курс
        if unwanted_instructor_ids and set(instructor_ids) & set(unwanted_instructor_ids):
            excluded_course_ids.append(course.id)

    # --- Нормативні дисципліни деканату поточного року ---
    normative_ids = sorted(fetch_normative_course_ids(db, student_id, academic_year))

    from ..services.plan_workload import latest_parsed_document, weekly_hours

    doc = latest_parsed_document(db, student_id, academic_year)
    normative_load = {
        t: {"credits": 0.0, "weekly_hours": 0.0, "complete": doc is not None} for t in ("autumn", "spring", "summer")
    }
    if doc:
        for entry in doc.normative_courses:
            row = normative_load[entry.trimester.value]
            row["credits"] += float(entry.credits)
            course = db.get(Course, entry.course_id) if entry.course_id else None
            hours = entry.weekly_hours
            if hours is None:
                hours = weekly_hours(course, entry.trimester.number)
            if hours is None:
                row["complete"] = False
            else:
                row["weekly_hours"] += float(hours)

    # --- Академічна історія студента (лише власна, FR-005, AGENTS.md §5) ---
    # Використання ШІ: Codex додав архівні PDF до історії AI. Перевірка: pytest.
    history = load_completed_history(db, student_id)
    excluded_course_ids = sorted(
        set(excluded_course_ids) | {course_id for year, course_id in history.archived_courses if year < academic_year}
    )
    history_records = [
        record
        for record in history.records
        if record.source != db_enums.RecordSource.DEANERY_DOCUMENT or record.academic_year < academic_year
    ]

    history_professional_ids: list[int] = []
    history_free_choice_ids: list[int] = []
    history_free_choice_credits = 0.0

    from ..services.semester_offerings import available_offerings

    by_course = {course.id: course for course in all_elective_courses}
    records_by_course = {}
    for rec in history_records:
        if rec.course_id is not None:
            records_by_course.setdefault(rec.course_id, []).append(rec)
    partial_continuations = set()
    for course_id, records in records_by_course.items():
        course = by_course.get(course_id)
        if course is None or course.semester_mode != "continuation":
            continue
        expected = {offering.trimester for offering in available_offerings(course)}
        completed = {record.trimester.number for record in records}
        if expected and all(record.academic_year == academic_year for record in records) and completed < expected:
            partial_continuations.add(course_id)

    for rec in history_records:
        if rec.course_id is None:
            continue
        if rec.category == db_enums.AcademicCategory.FREE_CHOICE:
            if rec.course_id not in partial_continuations:
                history_free_choice_ids.append(rec.course_id)
            history_free_choice_credits += rec.credits
        elif rec.category in (db_enums.AcademicCategory.PROFESSIONAL, db_enums.AcademicCategory.NORMATIVE):
            if rec.course_id not in partial_continuations:
                history_professional_ids.append(rec.course_id)

    # --- Плани попередніх років ---
    past_plans = db.scalars(
        select(IndividualPlan).where(
            IndividualPlan.student_id == student_id,
            IndividualPlan.academic_year < academic_year,
        )
    ).all()
    past_plan_course_ids = list({item.course_id for plan in past_plans for item in plan.items})

    # --- Сертифікатна програма (FR-013) ---
    certificate_program_name = None
    certificate_course_ids: list[int] = []
    if certificate_program_id and wants_certificate:
        cert_prog = db.get(CertificateProgram, certificate_program_id)
        if cert_prog and cert_prog.availability == db_enums.CertificateAvailability.AVAILABLE and not cert_prog.hidden:
            certificate_program_name = cert_prog.title
            certificate_course_ids = [c.course_id for c in cert_prog.courses if c.course_id is not None]

    return PromptContext(
        student_course_year=course_year,
        student_specialty=specialty,
        academic_year=academic_year,
        direction_ids=direction_ids,
        direction_names=direction_names,
        include_free_electives=include_free_electives,
        wants_certificate=wants_certificate,
        certificate_program_id=certificate_program_id,
        preferred_instructor_ids=(
            preferences_snapshot["preferred_instructor_ids"]
            if preferences_snapshot is not None
            else (
                [
                    ip.instructor_id
                    for ip in prefs.instructor_preferences
                    if ip.kind == db_enums.InstructorPreferenceKind.PREFERRED
                ]
                if prefs
                else []
            )
        ),
        certificate_program_name=certificate_program_name,
        certificate_course_ids=certificate_course_ids,
        load_levels=load_levels,
        available_courses=course_contexts,
        excluded_course_ids=excluded_course_ids,
        normative_course_ids=normative_ids,
        normative_load=normative_load,
        history_professional_ids=history_professional_ids,
        history_free_choice_ids=history_free_choice_ids,
        history_free_choice_credits_used=history_free_choice_credits,
        past_plan_course_ids=past_plan_course_ids,
    )


def build_prompt_parts(ctx: PromptContext) -> tuple[str, str]:
    """
    Будує системний + користувацький промпт.
    Повертає (prompt_text, sha256_hex).
    Небажані викладачі НЕ включаються як текст — тільки excluded_course_ids.
    """
    # Доступні курси (виключаємо excluded + нормативні + вже пройдені)
    all_excluded = (
        set(ctx.excluded_course_ids)
        | set(ctx.normative_course_ids)
        | set(ctx.history_professional_ids)
        | set(ctx.history_free_choice_ids)
    )
    available = [c for c in ctx.available_courses if c.id not in all_excluded]

    # Компактне представлення курсів для промпту
    courses_data = [
        {
            "id": c.id,
            "title": c.title,
            "description": c.description,
            "credits": c.credits,
            "semesters": c.semesters,
            "semester_mode": c.semester_mode,
            "trimester": c.trimester,
            "recommended_year": c.recommended_year,
            "direction_ids": c.direction_ids,
            "is_free_elective": c.is_free_elective,
        }
        for c in available
    ]

    free_elective_budget = max(0.0, FREE_ELECTIVE_LIMIT - ctx.history_free_choice_credits_used)

    cert_rule = ""
    if ctx.wants_certificate and ctx.certificate_program_name and ctx.certificate_course_ids:
        cert_rule = (
            f"10. The student wants to obtain certificate program '{ctx.certificate_program_name}'. "
            f"Prioritize including its courses (course_ids: {ctx.certificate_course_ids}) in the plan.\n"
        )

    system_prompt = (
        "You are an academic planning assistant for NaUKMA Faculty of Informatics. "
        "Your task is to build a personalized individual study plan for a student based on their preferences, "
        "academic history, and available elective courses.\n\n"
        "RULES:\n"
        "1. Only use courses from the provided catalog (available_courses). Do not invent course IDs.\n"
        "2. For alternatives choose one semester; for continuation include every listed semester. "
        "Never repeat a course in the same trimester.\n"
        "3. Assign each course to its correct trimester as listed in the catalog.\n"
        "4. For each course provide 2-3 alternatives available in all of its chosen trimesters.\n"
        "5. Write explanations in Ukrainian.\n"
        "6. Consider the student's load level preferences per trimester.\n"
        "7. Prioritize courses matching the student's direction_ids.\n"
        f"8. Free elective budget remaining: {free_elective_budget:.1f} credits. "
        "Use is_free_elective to determine the credit category.\n"
        f"9. Do not include courses the student has already completed (past_course_ids).\n{cert_rule}\n"
        "Return ONLY valid JSON matching this schema:\n"
        "{\n"
        '  "plan": [\n'
        '    {"trimester": "autumn|spring|summer", "course_id": <int>, '
        '"category": "professional|free_choice", "explanation": "<Ukrainian text>"}\n'
        "  ],\n"
        '  "alternatives": [\n'
        '    {"for_course_id": <int>, "alternatives": [{"course_id": <int>, "explanation": "<Ukrainian text>"}, ...]}\n'
        "  ],\n"
        '  "notices": [\n'
        '    {"code": "<string>", "message": "<Ukrainian text>", "course_id": <int|null>}\n'
        "  ]\n"
        "}"
    )

    from .selection import TRIMESTERS, seasons

    empty = [t for t in TRIMESTERS if not any(t in seasons(c) for c in available)]
    system_prompt += f"\nDo not generate courses for empty trimesters: {empty}.\n"
    system_prompt += (
        "Weekly contact hours come only from semesters.weekly_hours; "
        "ECTS is not hours/week. Max 25 including normative courses.\n"
    )
    user_data = {
        "student": {
            "course_year": ctx.student_course_year,
            "specialty": ctx.student_specialty,
            "academic_year": ctx.academic_year,
        },
        "preferences": {
            "direction_ids": ctx.direction_ids,
            "direction_names": ctx.direction_names,
            "load_levels": ctx.load_levels,
            "include_free_electives": ctx.include_free_electives,
            "wants_certificate": ctx.wants_certificate,
        },
        "normative_load": ctx.normative_load,
        "past_course_ids": sorted(
            set(ctx.past_plan_course_ids + ctx.history_professional_ids + ctx.history_free_choice_ids)
        ),
        "available_courses": courses_data,
    }

    if ctx.wants_certificate and ctx.certificate_program_name:
        user_data["preferences"]["certificate_program"] = {
            "id": ctx.certificate_program_id,
            "name": ctx.certificate_program_name,
            "course_ids": ctx.certificate_course_ids,
        }

    user_prompt = json.dumps(user_data, ensure_ascii=False)
    return system_prompt, user_prompt


def build_prompt(ctx: PromptContext) -> tuple[str, str]:
    """Render the same prompt used by the worker and hash its exact contents."""
    system_prompt, user_prompt = build_prompt_parts(ctx)
    full_text = system_prompt + "\n\n" + user_prompt
    sha256 = hashlib.sha256(full_text.encode()).hexdigest()
    return full_text, sha256
