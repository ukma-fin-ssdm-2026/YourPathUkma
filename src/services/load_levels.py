# Використання ШІ: Codex доповнив облік годин і кредитів #291; перевірка: pytest і лінтери.
"""
Класифікація тижневого навантаження студента та автоматичний розрахунок для 4 курсу (AGENTS.md §4, FR-003, US-009).

Використання ШІ: функцію classify_load_level написано за допомогою Claude (Anthropic).
Доповнено функціями розрахунку та розподілу навантаження для 4 курсу (calculate_auto_load_levels, distribute_auto_load)
за допомогою Antigravity (Gemini 2.5 Pro, Google DeepMind) для задачі #292.
Перевірка: pytest (tests/test_load_levels.py, tests/test_auto_load_4th_year.py), ruff.
Додатково (Antigravity): узгоджено з єдиним модулем обліку кредитів get_student_credit_summary для issue #288.
Використання ШІ: Codex підключив нормативні кредити без повторів; перевірка: pytest.
Використання ШІ: Codex додав перевірку реального набору дисциплін для #288; перевірка: pytest.
Використання ШІ: Claude Code додав ліміт року 4 курсу (60 або 62,5 за дозволом); перевірка: pytest.
Перевірка: pytest.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Dict

from .catalog_credit_fit import TRIMESTERS, CreditOption, credit_units, find_elective_distribution
from .plan_rules import (
    FREE_ELECTIVE_LIMIT,
    MAX_ANNUAL_CREDITS,
    STANDARD_ANNUAL_CREDITS,
    annual_credit_limit,
    format_credits,
    free_elective_remaining,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

LOW_LOAD_UPPER_BOUND = 20.0  # менше 20 год/тиждень: низьке
HIGH_LOAD_LOWER_BOUND = 23.0  # від 23 до 25 год/тиждень: високе
MAX_HOURS_PER_WEEK = 25.0
TOTAL_PROGRAM_CREDITS = 240.0


LEVEL_LABELS = {"low": "низьке", "medium": "середнє", "high": "високе"}
# Верхня межа рівня в годинах на тиждень: низьке < 20, середнє < 23 (виключно), високе ≤ 25
LEVEL_CEILINGS = {"low": LOW_LOAD_UPPER_BOUND, "medium": HIGH_LOAD_LOWER_BOUND, "high": MAX_HOURS_PER_WEEK}


def exceeds_level(level: str, hours_per_week: float) -> bool:
    """Чи виходять години за межу обраного рівня: 20 год уже середнє, 23 год уже високе, понад 25 неприпустимо."""
    if level == "high":
        return hours_per_week > MAX_HOURS_PER_WEEK
    ceiling = LEVEL_CEILINGS.get(level)
    return ceiling is not None and hours_per_week >= ceiling


class AutoLoadError(Exception):
    """Базовий виняток автоматичного розрахунку навантаження."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class TotalCreditsExceededError(AutoLoadError):
    """Зараховані кредити перевищують норматив 240."""

    def __init__(self, earned: float) -> None:
        super().__init__(
            code="TOTAL_CREDITS_EXCEEDED",
            message=f"Кількість зарахованих кредитів ({earned:g}) перевищує загальний норматив 240 кредитів",
        )


class InsufficientCatalogCoursesError(AutoLoadError):
    """У каталозі недостатньо вибіркових курсів для покриття залишку."""

    def __init__(self, available: float, needed: float) -> None:
        super().__init__(
            code="INSUFFICIENT_CATALOG_COURSES",
            message=(
                f"У каталозі недостатньо вибіркових дисциплін ({available:g} кр.) "
                f"для покриття необхідного залишку {needed:g} кр."
            ),
        )


class NormativeCreditsExceedRemainingError(AutoLoadError):
    """Обсяг нормативних дисциплін поточного року перевищує залишок до 240."""

    def __init__(self, normative: float, remaining: float) -> None:
        super().__init__(
            code="NORMATIVE_CREDITS_EXCEED_REMAINING",
            message=(
                f"Обсяг нормативних дисциплін ({normative:g} кр.) "
                f"перевищує залишок до виконання нормативу 240 ({remaining:g} кр.)"
            ),
        )


class YearCreditLimitError(AutoLoadError):
    """Залишок до 240 не вміщається в ліміт 4 курсу (60 або 62,5 за дозволом деканату)."""

    def __init__(self, remaining: float, allow_extended: bool) -> None:
        if remaining > MAX_ANNUAL_CREDITS:
            super().__init__(
                code="CREDITS_CATCH_UP_IMPOSSIBLE",
                message=(
                    f"До 240 кредитів лишилось {format_credits(remaining)} кр., а максимум на рік "
                    f"{format_credits(MAX_ANNUAL_CREDITS)}. "
                    "Завершити навчання за 4 роки вже неможливо."
                ),
            )
        else:
            super().__init__(
                code="EXTENDED_CREDITS_REQUIRED",
                message=(
                    f"До 240 кредитів лишилось {format_credits(remaining)} кр., а за замовчуванням на 4 курсі "
                    f"доступно {format_credits(STANDARD_ANNUAL_CREDITS)}. Якщо деканат дозволив більше, "
                    "увімкніть перемикач «Деканат дозволив до 62,5 кр.»."
                ),
            )


class LoadDistributionFailedError(AutoLoadError):
    """Неможливо розподілити навантаження без перевищення лімітів."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            code="LOAD_DISTRIBUTION_FAILED",
            message=f"Неможливо виконати автоматичний розподіл навантаження: {reason}",
        )


@dataclass(frozen=True)
class AutoLoadResult:
    autumn_level: str  # "low", "medium", "high"
    spring_level: str
    summer_level: str
    explanation: str
    earned_credits: float
    remaining_credits: float
    normative_credits: float
    remaining_elective_credits: float
    trimester_credits: Dict[str, float]  # {"autumn": 20.0, ...}


def classify_load_level(hours_per_week: float) -> str:
    """Повертає "low", "medium" або "high"; ValueError, якщо години поза діапазоном 0–25."""
    if not 0 <= hours_per_week <= MAX_HOURS_PER_WEEK:
        raise ValueError(f"Очікується 0–{MAX_HOURS_PER_WEEK:g} год/тиждень, отримано {hours_per_week:g}")
    if hours_per_week < LOW_LOAD_UPPER_BOUND:
        return "low"
    if hours_per_week < HIGH_LOAD_LOWER_BOUND:
        return "medium"
    return "high"


def distribute_auto_load(
    earned_credits: float,
    normative_by_trimester: Dict[str, float] | None = None,
    catalog_available_by_trimester: Dict[str, float] | None = None,
    total_program_credits: float = TOTAL_PROGRAM_CREDITS,
    max_hours_per_week: float = MAX_HOURS_PER_WEEK,
    weekly_by_trimester: Dict[str, float | None] | None = None,
    *,
    catalog_options: list[tuple[CreditOption, ...]] | None = None,
    free_credits_used: float = 0.0,
    known_hours_by_trimester: Dict[str, float] | None = None,
    allow_extended: bool = False,
) -> AutoLoadResult:
    """Розподіляє навантаження 4 курсу за залишком кредитів до 240 (чиста бізнес-логіка).

    Враховує:
    - зараховані кредити студента;
    - нормативні дисципліни поточного року за триместрами;
    - доступність вибіркових курсів у каталозі по триместрах;
    - реальні години, якщо відомі; кредити не обмежуються межею годин.
    """
    earned = round(float(earned_credits), 1)
    if earned > total_program_credits:
        raise TotalCreditsExceededError(earned)

    remaining_total = round(total_program_credits - earned, 1)
    # 4 курс: усі кредити, що лишились до 240, мають вміститися в ліміт останнього року
    if remaining_total > annual_credit_limit(4, allow_extended):
        raise YearCreditLimitError(remaining_total, allow_extended)

    # Нормативні дисципліни поточного року
    norm: Dict[str, float] = {"autumn": 0.0, "spring": 0.0, "summer": 0.0}
    if normative_by_trimester:
        for k in ("autumn", "spring", "summer"):
            norm[k] = round(float(normative_by_trimester.get(k, 0.0)), 1)

    total_normative = round(sum(norm.values()), 1)
    if total_normative > remaining_total:
        raise NormativeCreditsExceedRemainingError(total_normative, remaining_total)

    remaining_elective = round(remaining_total - total_normative, 1)
    # Credit targets are independent of the contact-hour limit.
    elective_capacity = {k: remaining_elective for k in ("autumn", "spring", "summer")}

    # Перевірка наявності дисциплін у каталозі
    if catalog_available_by_trimester is not None and remaining_elective > 0:
        catalog_avail = {
            k: round(float(catalog_available_by_trimester.get(k, 0.0)), 1) for k in ("autumn", "spring", "summer")
        }
        total_catalog = round(sum(catalog_avail.values()), 1)
        if total_catalog < remaining_elective:
            raise InsufficientCatalogCoursesError(total_catalog, remaining_elective)

        max_elective = {k: min(elective_capacity[k], catalog_avail[k]) for k in ("autumn", "spring", "summer")}
        if round(sum(max_elective.values()), 1) < remaining_elective:
            raise LoadDistributionFailedError(
                "Неможливо розподілити вибіркові дисципліни через обмеження доступності курсів у каталозі по триместрах"
            )
    else:
        max_elective = elective_capacity

    # Цільовий розподіл: прагнемо збалансувати навантаження по триместрах (target = remaining_total / 3)
    target_per_tri = remaining_total / 3.0
    allocated: Dict[str, float] = {}
    for k in ("autumn", "spring", "summer"):
        desired = max(0.0, target_per_tri - norm[k])
        allocated[k] = min(max_elective[k], round(desired, 1))

    cur_allocated = round(sum(allocated.values()), 1)
    diff = round(remaining_elective - cur_allocated, 1)

    # Коригування залишку
    if diff > 0:
        while diff > 0.05:
            available_keys = [k for k in ("autumn", "spring", "summer") if allocated[k] < max_elective[k] - 0.05]
            if not available_keys:
                raise LoadDistributionFailedError("Неможливо розподілити залишок кредитів без перевищення лімітів")
            best_k = min(available_keys, key=lambda k: (norm[k] + allocated[k], -max_elective[k]))
            step = min(diff, round(max_elective[best_k] - allocated[best_k], 1))
            if step <= 0:
                break
            allocated[best_k] = round(allocated[best_k] + step, 1)
            diff = round(diff - step, 1)
    elif diff < 0:
        while diff < -0.05:
            available_keys = [k for k in ("autumn", "spring", "summer") if allocated[k] > 0.05]
            if not available_keys:
                break
            best_k = max(available_keys, key=lambda k: norm[k] + allocated[k])
            step = min(abs(diff), allocated[best_k])
            if step <= 0:
                break
            allocated[best_k] = round(allocated[best_k] - step, 1)
            diff = round(diff + step, 1)

    # Підсумкові кредити по триместрах (нормативні + вибіркові)
    final_totals = {k: round(norm[k] + allocated[k], 1) for k in ("autumn", "spring", "summer")}
    final_diff = round(remaining_total - sum(final_totals.values()), 1)
    if abs(final_diff) > 0.05:
        for k in ("autumn", "spring", "summer"):
            if 0 <= final_totals[k] + final_diff:
                final_totals[k] = round(final_totals[k] + final_diff, 1)
                break

    if catalog_options is not None and remaining_elective > 0:
        available_hours = tuple(
            Decimal(str(max_hours_per_week)) - Decimal(str((known_hours_by_trimester or {}).get(term, 0)))
            for term in TRIMESTERS
        )
        target = credit_units(remaining_elective)
        args = (
            catalog_options,
            target,
            credit_units(free_elective_remaining(free_credits_used)),
            credit_units(FREE_ELECTIVE_LIMIT),
            available_hours,
            30,
        )
        desired = tuple(credit_units(final_totals[term] - norm[term]) for term in TRIMESTERS)
        selection = find_elective_distribution(*args, credit_limits=desired)
        if selection is None:
            selection = find_elective_distribution(*args)
        if selection is None:
            raise LoadDistributionFailedError(
                f"немає набору доступних дисциплін рівно на {remaining_elective:g} кр. "
                "з дотриманням категорій, ліміту вільного вибору й відомих контактних годин"
            )
        final_totals = {term: round(norm[term] + value / 10, 1) for term, value in zip(TRIMESTERS, selection)}

    actual_hours = weekly_by_trimester or {}
    levels = {}
    for k in ("autumn", "spring", "summer"):
        hours = actual_hours.get(k)
        known_hours = (known_hours_by_trimester or {}).get(k, hours)
        if known_hours is not None and known_hours > max_hours_per_week:
            raise LoadDistributionFailedError(f"Триместр {k}: {known_hours:g} год/тиждень перевищує 25")
        levels[k] = classify_load_level(hours) if hours is not None else "medium"
    autumn_lvl, spring_lvl, summer_lvl = (levels[k] for k in ("autumn", "spring", "summer"))

    explanation = (
        f"Автоматичний розрахунок для 4 курсу: зараховано {earned:g} кр., "
        f"нормативних у поточному році {total_normative:g} кр., залишок вибіркових {remaining_elective:g} кр. "
        f"Розподіл по триместрах: Осінь — {final_totals['autumn']:g} кр. ({autumn_lvl}), "
        f"Весна — {final_totals['spring']:g} кр. ({spring_lvl}), "
        f"Літо — {final_totals['summer']:g} кр. ({summer_lvl})."
    )

    if any(actual_hours.get(k) is None for k in levels):
        explanation += " Години неповні; medium є тимчасовим значенням, а не підтвердженим рівнем."
    if catalog_options is not None and remaining_elective > 0:
        explanation += " Рівні для вибраних дисциплін уточнюються після формування плану."

    return AutoLoadResult(
        autumn_level=autumn_lvl,
        spring_level=spring_lvl,
        summer_level=summer_lvl,
        explanation=explanation,
        earned_credits=earned,
        remaining_credits=remaining_total,
        normative_credits=total_normative,
        remaining_elective_credits=remaining_elective,
        trimester_credits=final_totals,
    )


def calculate_auto_load_levels(
    db: Session,
    student_id: int,
    academic_year: int,
    total_program_credits: float = TOTAL_PROGRAM_CREDITS,
    allow_extended: bool = False,
) -> AutoLoadResult:
    """Вираховує автоматичні рівні навантаження для студента 4 курсу за даними БД.

    Враховує:
    - зараховані кредити з AcademicRecord та затверджених планів попередніх років (без подвійного обліку);
    - нормативні дисципліни поточного року з розпізнаного документа деканату;
    - доступні вибіркові дисципліни з каталогу за триместрами.
    """
    from sqlalchemy import select

    # 1. Зараховані кредити без подвійного обліку (спільний облік історії та активних планів)
    from ..api.plan_checks import (
        already_counted,
        conflicting_offering,
        get_student_credit_summary,
        normative_course_ids,
    )
    from ..db import enums as db_enums
    from ..db.models.catalog import Course
    from ..db.models.users import StudentProfile
    from .course_classification import credit_category
    from .plan_workload import evaluate_plan_workload
    from .semester_offerings import available_offerings

    summary = get_student_credit_summary(db, student_id, candidate_academic_year=academic_year)
    normative_by_trimester = summary.candidate_normative_by_trimester
    earned_credits = round(summary.total_used - sum(normative_by_trimester.values()), 1)
    profile = db.get(StudentProfile, student_id)
    normative_ids = normative_course_ids(db, student_id, academic_year)
    evaluation = evaluate_plan_workload(db, student_id, academic_year, [])

    # 3. Доступні вибіркові дисципліни з каталогу по триместрах
    catalog_courses = db.scalars(
        select(Course)
        .where(
            Course.kind == db_enums.CourseKind.ELECTIVE,
            Course.publication_status == db_enums.PublicationStatus.PUBLISHED,
        )
        .order_by(Course.id)
    ).all()

    catalog_available = dict.fromkeys(TRIMESTERS, 0.0)
    catalog_options = []
    for course in catalog_courses:
        category = credit_category(course, profile.specialty if profile else None)
        if course.id in normative_ids or category == db_enums.AcademicCategory.NORMATIVE:
            continue
        offerings = available_offerings(course)
        bundles = [offerings] if course.semester_mode == "continuation" else [(offering,) for offering in offerings]
        free = category == db_enums.AcademicCategory.FREE_CHOICE
        options = []
        for bundle in bundles:
            if any(offering.credits > 30 for offering in bundle):
                continue
            if any(conflicting_offering(summary, course, academic_year, o.trimester, free) for o in bundle):
                continue
            credits = [0, 0, 0]
            hours = [Decimal(0)] * len(TRIMESTERS)
            for offering in bundle:
                index = offering.trimester - 1
                if not already_counted(summary, course, academic_year, offering.trimester):
                    credits[index] = credit_units(offering.credits)
                    term = TRIMESTERS[index]
                    catalog_available[term] += offering.credits
                if (course.id, offering.trimester) not in evaluation.included_offerings:
                    hours[index] = Decimal(str(offering.weekly_hours or 0))
            if any(credits):
                free_credits = sum(credit_units(o.credits) for o in bundle) if free else 0
                options.append(CreditOption(tuple(credits), tuple(hours), len(bundle), free_credits))
        if options:
            catalog_options.append(tuple(options))

    known_hours = {
        TRIMESTERS[int(t) - 1]: workload["known_weekly_hours"]
        for t, workload in evaluation.workload_by_trimester.items()
    }
    weekly = {
        db_enums.Trimester.from_number(int(t)).value: (w["known_weekly_hours"] if w["complete"] else None)
        for t, w in evaluation.workload_by_trimester.items()
    }
    return distribute_auto_load(
        weekly_by_trimester=weekly,
        earned_credits=earned_credits,
        normative_by_trimester=normative_by_trimester,
        catalog_available_by_trimester=catalog_available,
        total_program_credits=total_program_credits,
        catalog_options=catalog_options,
        free_credits_used=summary.free_choice_used,
        known_hours_by_trimester=known_hours,
        allow_extended=allow_extended,
    )
