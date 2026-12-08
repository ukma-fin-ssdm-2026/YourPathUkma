# Використання ШІ: Codex уніфікував статуси й коди порушень плану (#288); перевірка: pytest.
# Використання ШІ: Codex додав спільний облік нормативних кредитів #288; перевірка: pytest і Ruff.
# Використання ШІ: Codex доповнив облік годин і кредитів #291; перевірка: pytest і лінтери.
# Використання ШІ: Codex підключив серверні категорії до кредитних перевірок #289. Перевірка: pytest.
"""
Перевірки плану, яким потрібні каталог і історія студента в БД. Точки входу: enforce_plan_rules (POST/PUT)
і enforce_submit_rules (подання плану).

Правила лежать у src/services/plan_rules.py, тут лише запити до БД і перетворення на ApiError (422).

Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: tests/test_plan_rules.py
(збір порушень без БД), ручний запуск POST/PUT /plans у Swagger UI, Black, flake8, bandit.
Додатково (Claude): збір усіх правил в одному місці (дублікати, лише вільний вибір, ліміт 25, конфлікт з
документом деканату), enforce_submit_rules для подання плану. Перевірка: ручний огляд; pytest і лінтери
запустити перед комітом.
Додатково (Antigravity, Gemini 2.5 Pro): спільний облік кредитів студента (get_student_credit_summary),
виключення дублювання між історією та планами, перевірка ліміту 240 кредитів, блокування
(lock_student_for_credits) для issue #288. Перевірка: tests/test_credit_accounting_reconciliation.py, pytest.
"""

import os
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import enums as db_enums
from ..db.base import normalize_text
from ..db.models import Course, IndividualPlan
from ..db.models.users import StudentProfile
from ..services import plan_rules
from ..services.academic_history import load_completed_history
from ..services.course_classification import credit_category
from ..services.plan_workload import latest_parsed_document, semester_credits
from .common import ApiError, ErrorDetail

ACTIVE_PLAN_STATUSES = (
    db_enums.PlanStatus.SUBMITTED,
    db_enums.PlanStatus.AWAITING_DEANERY,
    db_enums.PlanStatus.APPROVED,
)


@dataclass(frozen=True)
class StudentCreditSummary:
    """Спільний стан кредитів студента за програмою (AGENTS.md §4, §10, issue #288)."""

    history_total: float
    history_free: float
    history_professional: float
    committed_plans_total: float
    committed_plans_free: float
    committed_plans_professional: float
    total_used: float
    free_choice_used: float
    professional_used: float
    recorded_course_ids: Set[int]
    archived_course_ids: Set[int]
    seen_committed_course_ids: Set[int]
    counted_offerings: set
    counted_credits: dict
    complete: bool
    candidate_normative_by_trimester: dict[str, float]
    credits_by_year: dict[int, float]


def get_student_credit_summary(
    db: Session,
    student_id: int,
    exclude_plan_id: Optional[int] = None,
    exclude_academic_year: Optional[int] = None,
    *,
    candidate_academic_year: Optional[int] = None,
) -> StudentCreditSummary:
    """
    Спільний облік кредитів студента:
    1. Завершені дисципліни з AcademicRecord.
    2. Актуальні зобов'язання за активними планами (SUBMITTED, AWAITING_DEANERY, APPROVED), крім exclude_plan_id.
       Чернетки (DRAFT) не резервують кредити одночасно.
    3. Виключення подвійного обліку: якщо план або дисципліна вже є в AcademicRecord, вона не рахується з плану.
    4. Нормативні з документів активних планів та документа року кандидата додаються один раз.
    """
    history = load_completed_history(db, student_id)

    history_total = 0.0
    history_free = 0.0
    history_prof = 0.0
    recorded_course_ids: Set[int] = set()
    archived_course_ids = {
        course_id
        for year, course_id in history.archived_courses
        if candidate_academic_year is None or year < candidate_academic_year
    }
    recorded_offerings = set()
    counted_credits = {}
    counted_titles = {}
    complete = True
    credits_by_year: dict[int, float] = defaultdict(float)

    for r in history.records:
        if (
            r.source == db_enums.RecordSource.DEANERY_DOCUMENT
            and candidate_academic_year is not None
            and r.academic_year >= candidate_academic_year
        ):
            continue
        history_total += r.credits
        credits_by_year[r.academic_year] += r.credits
        if r.category == db_enums.AcademicCategory.FREE_CHOICE:
            history_free += r.credits
        elif r.category == db_enums.AcademicCategory.PROFESSIONAL:
            history_prof += r.credits
        title_key = (normalize_text(r.title), r.academic_year, r.trimester.number)
        counted_titles.setdefault(title_key, set()).add(r.course_id)
        if r.course_id is not None:
            recorded_course_ids.add(r.course_id)
            recorded_offerings.add((r.course_id, r.academic_year, r.trimester.number))
            counted_credits[(r.course_id, r.academic_year, r.trimester.number)] = (
                float(r.credits),
                r.category == db_enums.AcademicCategory.FREE_CHOICE,
            )

    query = select(IndividualPlan).where(
        IndividualPlan.student_id == student_id,
        IndividualPlan.status.in_(ACTIVE_PLAN_STATUSES),
    )
    if exclude_plan_id is not None:
        query = query.where(IndividualPlan.id != exclude_plan_id)
    if exclude_academic_year is not None:
        query = query.where(IndividualPlan.academic_year != exclude_academic_year)

    committed_plans = db.scalars(query.order_by(IndividualPlan.id)).all()

    committed_total = 0.0
    committed_free = 0.0
    committed_prof = 0.0

    seen_offerings = set(recorded_offerings)
    seen_terms = {(course_id, trimester) for course_id, _, trimester in recorded_offerings}
    seen_choices = {}
    for plan in committed_plans:
        for item in plan.items:
            key = (item.course_id, plan.academic_year, item.trimester.number)
            if item.course.semester_mode == "continuation":
                if any(
                    cid == item.course_id and was_free != (item.category == db_enums.PlanItemCategory.FREE_CHOICE)
                    for (cid, _, _), (_, was_free) in counted_credits.items()
                ):
                    complete = False
                if (item.course_id, item.trimester.number) in seen_terms:
                    continue
            elif item.course_id in recorded_course_ids:
                continue
            elif item.course.semester_mode == "alternatives" and item.course_id in seen_choices:
                if seen_choices[item.course_id] != (plan.academic_year, item.trimester.number, item.category):
                    complete = False
                continue
            elif item.course.semester_mode == "alternatives":
                seen_choices[item.course_id] = (plan.academic_year, item.trimester.number, item.category)
            elif key in seen_offerings:
                continue
            seen_offerings.add(key)
            seen_terms.add((item.course_id, item.trimester.number))
            credits = semester_credits(item.course, item.trimester.number) if item.course else None
            if credits is None:
                complete = False
            credits = float(credits or 0)
            counted_credits[key] = (credits, item.category == db_enums.PlanItemCategory.FREE_CHOICE)
            title_key = (normalize_text(item.course.title), plan.academic_year, item.trimester.number)
            counted_titles.setdefault(title_key, set()).add(item.course_id)
            committed_total += credits
            credits_by_year[plan.academic_year] += credits
            if item.category == db_enums.PlanItemCategory.FREE_CHOICE:
                committed_free += credits
            elif item.category == db_enums.PlanItemCategory.PROFESSIONAL:
                committed_prof += credits

    committed_course_ids = {key[0] for key in seen_offerings - recorded_offerings}
    documents = {
        plan.deanery_document.id: plan.deanery_document
        for plan in committed_plans
        if plan.deanery_document is not None
        and plan.deanery_document.student_id == student_id
        and plan.deanery_document.academic_year == plan.academic_year
    }
    candidate_document = (
        latest_parsed_document(db, student_id, candidate_academic_year) if candidate_academic_year is not None else None
    )
    candidate_document_id = None
    if candidate_document is not None and candidate_document.id not in documents:
        candidate_document_id = candidate_document.id
        documents[candidate_document_id] = candidate_document

    # A legacy row without an ID only matches by title when the identity is unambiguous.
    normative_entries = [
        (document, entry, (normalize_text(entry.raw_title), document.academic_year, entry.trimester.number))
        for document in documents.values()
        for entry in document.normative_courses
    ]
    title_aliases = {key: ids - {None} for key, ids in counted_titles.items()}
    for _, entry, title_key in normative_entries:
        if entry.course_id is not None:
            title_aliases.setdefault(title_key, set()).add(entry.course_id)

    candidate_normative_by_trimester: dict[str, float] = {}
    for document, entry, title_key in normative_entries:
        key = (entry.course_id, document.academic_year, entry.trimester.number)
        title_ids = counted_titles.setdefault(title_key, set())
        aliases = title_aliases.get(title_key, set())
        matches_legacy_title = len(aliases) <= 1 and (
            (None in title_ids and entry.course_id is not None) or (entry.course_id is None and bool(title_ids))
        )
        already_counted_entry = key in seen_offerings or entry.course_id in title_ids or matches_legacy_title
        title_ids.add(entry.course_id)
        if entry.course_id is not None:
            seen_offerings.add(key)
        if already_counted_entry:
            continue
        if entry.course_id is not None:
            counted_credits[key] = (float(entry.credits), False)
        credits_by_year[document.academic_year] += entry.credits
        if document.id == candidate_document_id:
            trimester = entry.trimester.value
            candidate_normative_by_trimester[trimester] = round(
                candidate_normative_by_trimester.get(trimester, 0.0) + entry.credits, 1
            )
        else:
            committed_total += entry.credits

    total_used = round(history_total + committed_total + sum(candidate_normative_by_trimester.values()), 1)
    free_choice_used = round(history_free + committed_free, 1)
    professional_used = round(history_prof + committed_prof, 1)

    return StudentCreditSummary(
        history_total=round(history_total, 1),
        history_free=round(history_free, 1),
        history_professional=round(history_prof, 1),
        committed_plans_total=round(committed_total, 1),
        committed_plans_free=round(committed_free, 1),
        committed_plans_professional=round(committed_prof, 1),
        total_used=total_used,
        free_choice_used=free_choice_used,
        professional_used=professional_used,
        recorded_course_ids=recorded_course_ids,
        archived_course_ids=archived_course_ids,
        seen_committed_course_ids=committed_course_ids,
        counted_offerings=seen_offerings,
        counted_credits=counted_credits,
        complete=complete,
        candidate_normative_by_trimester=candidate_normative_by_trimester,
        credits_by_year={year: round(value, 1) for year, value in credits_by_year.items()},
    )


def lock_student_for_credits(db: Session, student_id: int) -> None:
    """
    Блокує рядок StudentProfile до завершення транзакції (FOR UPDATE) для забезпечення
    атомарності перевірки лімітів при паралельних мутаціях (створення/зміна/подання планів, історія).
    На SQLite блокування ігнорується.
    """
    db.execute(select(StudentProfile.user_id).where(StudentProfile.user_id == student_id).with_for_update())


def free_elective_used_in_other_plans(db: Session, student_id: int, exclude_plan_id: Optional[int] = None) -> float:
    """
    Кредити вільного вибору в усіх завершених і поданих планах студента (без чернеток), крім `exclude_plan_id`.
    Ліміт 25 кредитів діє за ВСІ роки разом.
    """
    return get_student_credit_summary(db, student_id, exclude_plan_id).free_choice_used


def normative_course_ids(db: Session, student_id: int, academic_year: int) -> Set[int]:
    """Дисципліни каталогу, на які студента записав деканат у документі за цей рік."""
    doc = latest_parsed_document(db, student_id, academic_year)
    return {entry.course_id for entry in doc.normative_courses if entry.course_id is not None} if doc else set()


def student_course_categories(
    db: Session, student_id: int, courses: Dict[int, Course]
) -> Dict[int, db_enums.AcademicCategory]:
    profile = db.get(StudentProfile, student_id)
    specialty = profile.specialty if profile else None
    return {course_id: credit_category(course, specialty) for course_id, course in courses.items()}


def student_category_violations(
    items: Sequence, categories: Dict[int, db_enums.AcademicCategory]
) -> List[plan_rules.Violation]:
    violations = []
    for index, item in enumerate(items):
        category = categories.get(item.course_id)
        if category is None:
            continue
        if category == db_enums.AcademicCategory.NORMATIVE:
            violations.append(
                plan_rules.Violation(
                    "NORMATIVE_COURSE",
                    "Дисципліна обов’язкова за освітньою програмою",
                    f"items.{index}.course_id",
                )
            )
        elif item.is_free_elective != (category == db_enums.AcademicCategory.FREE_CHOICE):
            violations.append(
                plan_rules.Violation(
                    "FREE_ELECTIVE_FLAG_MISMATCH",
                    "Категорія не відповідає освітній програмі студента",
                    f"items.{index}.is_free_elective",
                )
            )
    return violations


def already_counted(summary, course, academic_year, trimester):
    if course.semester_mode == "continuation":
        return any(cid == course.id and term == trimester for cid, _, term in summary.counted_offerings)
    if course.semester_mode == "alternatives":
        return any(cid == course.id for cid, _, _ in summary.counted_offerings)
    return (
        course.id in summary.recorded_course_ids or (course.id, academic_year, trimester) in summary.counted_offerings
    )


def archived_course_violations(summary: StudentCreditSummary, items: Sequence) -> List[plan_rules.Violation]:
    return [
        plan_rules.Violation(
            "COURSE_ALREADY_COMPLETED",
            "Дисципліна вже є у завантаженому плані за попередній навчальний рік",
            f"items.{index}.course_id",
        )
        for index, item in enumerate(items)
        if item.course_id in summary.archived_course_ids
    ]


def conflicting_offering(summary, course, academic_year, trimester, is_free_elective):
    if course.semester_mode not in {"alternatives", "continuation"}:
        return False
    category_conflict = any(
        cid == course.id and was_free != is_free_elective
        for (cid, _, _), (_, was_free) in summary.counted_credits.items()
    )
    return category_conflict or (
        course.semester_mode != "continuation"
        and course.id in summary.seen_committed_course_ids
        and (course.id, academic_year, trimester) not in summary.counted_offerings
    )


def documents_required() -> bool:
    """
    Чи вимагає сервер документи деканату за всі роки 1…курс (за замовчуванням так).
    DEANERY_DOCUMENTS_REQUIRED=0 вимикає вимогу лише для локальної розробки й старих тестів.
    """
    return os.getenv("DEANERY_DOCUMENTS_REQUIRED", "1") != "0"


def document_requirement_violations(
    db: Session, student_id: int, academic_year: int, course_year: int
) -> List[plan_rules.Violation]:
    """DEANERY_DOCUMENT_REQUIRED за кожен рік 1…курс без розпізнаного документа деканату."""
    if not documents_required():
        return []
    available = {
        year
        for _, year in plan_rules.required_document_years(academic_year, course_year)
        if latest_parsed_document(db, student_id, year) is not None
    }
    return plan_rules.check_required_documents(academic_year, course_year, available)


def credit_planning_issues(
    db: Session,
    student_id: int,
    academic_year: int,
    course_year: int,
    year_credits: float,
    allow_extended: bool,
    summary: Optional[StudentCreditSummary] = None,
    *,
    data_complete: bool = True,
) -> tuple[List[plan_rules.Violation], List[plan_rules.Violation]]:
    """
    Ліміт кредитів на рік і досяжність 240 за 4 роки (помилки, попередження).

    Досяжність рахуємо лише коли відомі кредити всіх попередніх років (є документи за кожен курс);
    інакше E було б занижене й заблокувало б нормальний план.
    """
    errors = plan_rules.check_annual_credit_cap(course_year, year_credits, allow_extended)
    warnings: List[plan_rules.Violation] = []
    if not data_complete:
        return errors, warnings
    summary = summary or get_student_credit_summary(db, student_id, candidate_academic_year=academic_year)
    credits_before = round(sum(value for year, value in summary.credits_by_year.items() if year < academic_year), 1)
    catch_up_errors, catch_up_warnings = plan_rules.check_catch_up(
        course_year, credits_before, year_credits, allow_extended
    )
    return errors + catch_up_errors, warnings + catch_up_warnings


def _collect_violations(
    db: Session,
    student_id: int,
    academic_year: int,
    items: Sequence,
    courses: Dict[int, Course],
    exclude_plan_id: Optional[int] = None,
    course_year: Optional[int] = None,
) -> List[plan_rules.Violation]:
    categories = student_course_categories(db, student_id, courses)
    free_ids = {
        course_id for course_id, category in categories.items() if category == db_enums.AcademicCategory.FREE_CHOICE
    }
    violations = []
    if course_year is not None:
        violations += document_requirement_violations(db, student_id, academic_year, course_year)
    violations += plan_rules.check_duplicate_courses([(item.course_id, item.trimester) for item in items])
    violations += plan_rules.check_not_only_free_electives([item.course_id in free_ids for item in items])
    violations += student_category_violations(items, categories)

    credit_summary = get_student_credit_summary(db, student_id, exclude_plan_id, candidate_academic_year=academic_year)
    violations += archived_course_violations(credit_summary, items)
    if not credit_summary.complete:
        violations.append(plan_rules.Violation("CREDITS_DATA_INCOMPLETE", "Бракує кредитів у зобов’язаннях", "items"))
    for index, item in enumerate(items):
        if conflicting_offering(
            credit_summary, courses[item.course_id], academic_year, item.trimester, item.course_id in free_ids
        ):
            violations.append(
                plan_rules.Violation(
                    "COURSE_OFFERING_CONFLICT", "Інший варіант курсу вже є в активному плані", f"items.{index}"
                )
            )
    # Вже зарахований семестр або активне зобов'язання не резервує кредити вдруге.
    uncounted = [
        item
        for item in items
        if not already_counted(credit_summary, courses[item.course_id], academic_year, item.trimester)
    ]
    # Кредити рахуються за каталогом дисциплін
    current_free = round(
        sum(
            semester_credits(courses[item.course_id], item.trimester) or 0
            for item in uncounted
            if item.course_id in free_ids
        ),
        1,
    )
    current_total = round(sum(semester_credits(courses[item.course_id], item.trimester) or 0 for item in uncounted), 1)

    plan_free = round(
        sum(
            semester_credits(courses[item.course_id], item.trimester) or 0
            for item in items
            if item.course_id in free_ids
        ),
        1,
    )
    violations += plan_rules.check_free_elective_in_plan(plan_free)
    violations += plan_rules.check_free_elective_total(current_free, credit_summary.free_choice_used)
    violations += plan_rules.check_total_program_credits(current_total, credit_summary.total_used)

    normative = normative_course_ids(db, student_id, academic_year)
    violations += plan_rules.check_deanery_conflicts(
        [(index, item.course_id) for index, item in enumerate(items)], normative
    )
    return violations


def _to_details(violations: List[plan_rules.Violation]) -> List[ErrorDetail]:
    return [ErrorDetail(field=v.field or "items", code=v.code, message=f"{v.code}: {v.message}") for v in violations]


def enforce_plan_rules(
    db: Session,
    student_id: int,
    payload,
    courses: Dict[int, Course],
    exclude_plan_id: Optional[int] = None,
) -> None:
    """Викликати після _check_catalog. Збирає всі порушення й кидає один 422 VALIDATION_ERROR."""
    violations = _collect_violations(
        db, student_id, payload.academic_year, payload.items, courses, exclude_plan_id, payload.course
    )
    violations += plan_rules.check_load_levels(payload.course, "load_levels" in payload.model_fields_set)

    if violations:
        raise ApiError(422, "VALIDATION_ERROR", "План порушує бізнес-правила", _to_details(violations))


def enforce_submit_rules(db: Session, plan: IndividualPlan, items: Sequence, courses: Dict[int, Course]) -> None:
    """Перевірки перед поданням плану. Порушення → 422 PLAN_VALIDATION_FAILED."""
    violations: List[plan_rules.Violation] = []
    if not items:
        violations.append(
            plan_rules.Violation(code="EMPTY_PLAN", message="План не містить жодної дисципліни", field="items")
        )
    else:
        violations += _collect_violations(
            db, plan.student_id, plan.academic_year, items, courses, plan.id, plan.course_year
        )
    from ..services.plan_workload import evaluate_plan_workload

    # Обраний рівень навантаження обмежує години; на 4 курсі рівні розраховує сервер
    chosen_levels = (
        None
        if plan.course_year == plan_rules.COURSE_WITHOUT_LOAD_CHOICE
        else {"autumn": plan.load_autumn, "spring": plan.load_spring, "summer": plan.load_summer}
    )
    evaluation = evaluate_plan_workload(db, plan.student_id, plan.academic_year, items, chosen_levels)
    violations += evaluation.errors
    no_missing_documents = not document_requirement_violations(
        db, plan.student_id, plan.academic_year, plan.course_year
    )
    errors, _ = credit_planning_issues(
        db,
        plan.student_id,
        plan.academic_year,
        plan.course_year,
        evaluation.year_total_credits,
        plan.allow_extended_credits,
        data_complete=no_missing_documents and documents_required(),
    )
    violations += errors
    if violations:
        raise ApiError(
            422,
            "PLAN_VALIDATION_FAILED",
            "План не проходить перевірку нормативів при поданні",
            _to_details(violations),
        )
