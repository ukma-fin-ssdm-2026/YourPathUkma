"""
Чисті бізнес-правила індивідуального плану (AGENTS.md §4 і §10) без залежності від FastAPI та БД.

Функції приймають прості значення й повертають список порушень, тому тестуються без сервера.
Перетворення порушень на відповідь 422 робить шар API (src/api/plan_checks.py).

Використання ШІ: файл створено за допомогою Claude (Anthropic) за вимогами AGENTS.md і contract.md.
Додатково (Claude): правила дублікатів, «лише вільний вибір», ліміту в межах плану й конфлікту з нормативними
дисциплінами деканату перенесено сюди з плану API, щоб мати одне джерело правил.
Перевірка: unit-тести tests/test_plan_rules.py (потрібно оновити й запустити), Black, flake8, bandit, ручний огляд.
Доповнено правилом перевірки загального ліміту програми 240 кредитів (check_total_program_credits)
та узгодження обліку кредитів за допомогою Antigravity (Gemini 2.5 Pro) для issue #288.
Перевірка: tests/test_plan_rules.py, tests/test_credit_accounting_reconciliation.py.
"""

import math
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence, Set, Tuple

FREE_ELECTIVE_LIMIT = 25.0
ANNUAL_MIN_CREDITS = 57.0
COURSE_WITHOUT_LOAD_CHOICE = 4
TOTAL_PROGRAM_CREDITS = 240.0
PROGRAM_YEARS = 4
MAX_ANNUAL_CREDITS = 62.5  # жорсткий максимум на рік; понад 60 лише за окремим дозволом деканату
STANDARD_ANNUAL_CREDITS = 60.0  # орієнтир на рік і типовий ліміт 4 курсу


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    field: Optional[str] = None


def check_duplicate_courses(course_ids: Sequence) -> List[Violation]:
    """Не дозволяє повторення ідентичних дисциплін або семестрових слотів."""
    if len(course_ids) == len(set(course_ids)):
        return []
    return [
        Violation(
            code="DUPLICATE_COURSE",
            message="Дисципліна не може повторюватись в одному триместрі",
        )
    ]


def check_not_only_free_electives(free_flags: Sequence[bool]) -> List[Violation]:
    """Лише вільний вибір без профорієнтовних заборонено (AGENTS.md §4)."""
    if free_flags and all(free_flags):
        return [
            Violation(
                code="ONLY_FREE_ELECTIVES",
                message="Не можна обрати лише дисципліни вільного вибору без профорієнтовних",
            )
        ]
    return []


def check_free_elective_in_plan(current_credits: float) -> List[Violation]:
    """Ліміт 25 кредитів вільного вибору в межах самого плану."""
    total = round(current_credits, 1)
    if total <= FREE_ELECTIVE_LIMIT:
        return []
    return [
        Violation(
            code="FREE_ELECTIVE_LIMIT_EXCEEDED",
            message=f"Перевищено ліміт вільного вибору: {total:g} > {FREE_ELECTIVE_LIMIT:g} кредитів",
        )
    ]


def check_free_elective_total(current_credits: float, used_in_other_plans: float) -> List[Violation]:
    """
    Ліміт 25 кредитів вільного вибору діє сумарно за всі 4 роки.
    Перевірку в межах одного плану робить check_free_elective_in_plan, тому тут лише випадок,
    коли в історії або інших поданих планах студента вже є вільний вибір.
    """
    if used_in_other_plans <= 0:
        return []
    total = round(current_credits + used_in_other_plans, 1)
    if total <= FREE_ELECTIVE_LIMIT:
        return []
    remaining = max(0.0, round(FREE_ELECTIVE_LIMIT - used_in_other_plans, 1))
    return [
        Violation(
            code="FREE_ELECTIVE_TOTAL_EXCEEDED",
            message=(
                f"Перевищено ліміт вільного вибору за всі роки: {total} > {FREE_ELECTIVE_LIMIT:g} кредитів "
                f"(вже використано {used_in_other_plans:g}, "
                f"у цьому плані можна обрати не більше {remaining:g})"
            ),
            field="items",
        )
    ]


def check_total_program_credits(current_credits: float, used_credits: float) -> List[Violation]:
    """
    Сумарний ліміт 240 кредитів за 4 роки програми (AGENTS.md §4, FR-003, FR-010).
    Враховує кредити поточного плану разом із уже зарахованими в історії та активних планах.
    """
    if used_credits < 0 or current_credits < 0:
        raise ValueError("Кількість кредитів не може бути від'ємною")
    total = round(current_credits + used_credits, 1)
    if total <= TOTAL_PROGRAM_CREDITS:
        return []
    remaining = max(0.0, round(TOTAL_PROGRAM_CREDITS - used_credits, 1))
    return [
        Violation(
            code="TOTAL_CREDITS_EXCEEDED",
            message=(
                f"Перевищено ліміт кредитів за програму: {total:g} > {TOTAL_PROGRAM_CREDITS:g} кредитів "
                f"(вже зараховано або заплановано {used_credits:g}, "
                f"у цьому плані можна обрати не більше {remaining:g})"
            ),
            field="items",
        )
    ]


def check_deanery_conflicts(courses: Iterable[Tuple[int, int]], normative_ids: Set[int]) -> List[Violation]:
    """
    courses: пари (індекс елемента, course_id). Не можна обрати вибірково дисципліну,
    на яку студента вже записав деканат (AGENTS.md §4, «Документ деканату»).
    """
    return [
        Violation(
            code="NORMATIVE_CONFLICT",
            message=f"Дисципліна {course_id} уже є в нормативному плані деканату на цей рік",
            field=f"items.{index}.course_id",
        )
        for index, course_id in courses
        if course_id in normative_ids
    ]


def check_load_levels(course_year: int, load_levels_sent: bool) -> List[Violation]:
    """4 курс: вибір навантаження вимкнено, воно рахується автоматично (AGENTS.md §4)."""
    if course_year == COURSE_WITHOUT_LOAD_CHOICE and load_levels_sent:
        return [
            Violation(
                code="LOAD_LEVELS_NOT_ALLOWED",
                message="На 4 курсі навантаження розраховується автоматично, load_levels передавати не можна",
                field="load_levels",
            )
        ]
    return []


def free_elective_remaining(used: float) -> float:
    """
    Функція що дозволяє порахувати к-ть кредитів вільного вибору, що може обрати студент
    на основі того, скільки у нього вже обрано кредитів вільного вибору.
    """
    if used < 0:
        raise ValueError
    return round(max(0, FREE_ELECTIVE_LIMIT - used), 1)


def check_annual_minimum(year_credits: float) -> List[Violation]:
    """Мінімум 57 кредитів за навчальний рік, навіть за низького навантаження (AGENTS.md §4)."""
    if year_credits < 0:
        raise ValueError("Кількість кредитів не може бути від'ємною")
    if year_credits >= ANNUAL_MIN_CREDITS:
        return []
    missing = round(ANNUAL_MIN_CREDITS - year_credits, 1)
    return [
        Violation(
            code="ANNUAL_MINIMUM_NOT_MET",
            message=f"Замало кредитів за рік: {year_credits:g} < {ANNUAL_MIN_CREDITS:g}, бракує {missing:g}",
        )
    ]


def format_credits(value: float) -> str:
    """Число з комою як десятковим роздільником («63,5»), без зайвих нулів."""
    return f"{round(value, 1):g}".replace(".", ",")


def annual_credit_limit(course_year: int, allow_extended: bool = False) -> float:
    """
    Ліміт кредитів на навчальний рік. Для 2–3 курсів це жорсткий максимум 62,5.
    На 4 курсі за замовчуванням 60, а 62,5 лише коли студент підтвердив дозвіл деканату.
    """
    if course_year == PROGRAM_YEARS and not allow_extended:
        return STANDARD_ANNUAL_CREDITS
    return MAX_ANNUAL_CREDITS


def check_annual_credit_cap(course_year: int, year_credits: float, allow_extended: bool = False) -> List[Violation]:
    """Не більше 62,5 кр. на рік; на 4 курсі за замовчуванням не більше 60."""
    limit = annual_credit_limit(course_year, allow_extended)
    if round(year_credits, 1) <= limit:
        return []
    hint = ""
    if course_year == PROGRAM_YEARS and not allow_extended and round(year_credits, 1) <= MAX_ANNUAL_CREDITS:
        hint = " Якщо деканат дозволив більше, увімкніть перемикач «Деканат дозволив до 62,5 кр.»."
    return [
        Violation(
            code="YEAR_CREDITS_EXCEEDED",
            message=(
                f"Забагато кредитів за рік: {format_credits(year_credits)} > {format_credits(limit)}. "
                f"Максимум на рік {format_credits(MAX_ANNUAL_CREDITS)} кр., "
                f"а доступно за замовчуванням {format_credits(STANDARD_ANNUAL_CREDITS)}."
                f"{hint}"
            ),
            field="items",
        )
    ]


def check_catch_up(
    course_year: int,
    credits_before: float,
    year_credits: float,
    allow_extended: bool = False,
) -> Tuple[List[Violation], List[Violation]]:
    """
    Чи можна ще набрати 240 кредитів за 4 роки. Повертає (помилки, попередження).

    2–3 курси: після цього року лишається n = 4 − курс років по 62,5 кр. максимум. Якщо навіть цього не вистачає,
    це помилка CREDITS_CATCH_UP_IMPOSSIBLE; середнє між 60 і 62,5 дає попередження.
    4 курс: останній рік, тож порівнюємо залишок до 240 з лімітом року. Кредити можна додати лише в цей рік.
    """
    if credits_before < 0 or year_credits < 0:
        raise ValueError("Кількість кредитів не може бути від'ємною")
    remaining = round(TOTAL_PROGRAM_CREDITS - credits_before - year_credits, 1)
    if remaining <= 0:
        return [], []  # перевищення 240 перевіряє check_total_program_credits

    years_left = PROGRAM_YEARS - course_year
    if years_left <= 0:
        need = round(TOTAL_PROGRAM_CREDITS - credits_before, 1)
        if need > MAX_ANNUAL_CREDITS:
            return [
                Violation(
                    code="CREDITS_CATCH_UP_IMPOSSIBLE",
                    message=(
                        f"До 240 кредитів лишилось {format_credits(need)} кр., а це більше за максимум на рік "
                        f"({format_credits(MAX_ANNUAL_CREDITS)}). Завершити навчання за 4 роки вже неможливо."
                    ),
                    field="items",
                )
            ], []
        if need > annual_credit_limit(course_year, allow_extended):
            return [
                Violation(
                    code="EXTENDED_CREDITS_REQUIRED",
                    message=(
                        f"До 240 кредитів лишилось {format_credits(need)} кр., а за замовчуванням на 4 курсі доступно "
                        f"{format_credits(STANDARD_ANNUAL_CREDITS)}. Якщо деканат дозволив більше, увімкніть перемикач "
                        "«Деканат дозволив до 62,5 кр.»."
                    ),
                    field="items",
                )
            ], []
        return [], []

    average = remaining / years_left
    if average > MAX_ANNUAL_CREDITS + 1e-9:
        add = math.ceil((remaining - years_left * MAX_ANNUAL_CREDITS) * 10 - 1e-9) / 10
        return [
            Violation(
                code="CREDITS_CATCH_UP_IMPOSSIBLE",
                message=(
                    "Щоб завершити за 4 роки, на наступні роки потрібно набирати в середньому "
                    f"{format_credits(average)} кр. на рік. Навіть якщо ви мегамозок, ризик не отримати диплом "
                    "дуже зростає, це практично неможливо: "
                    f"максимум {format_credits(MAX_ANNUAL_CREDITS)}, і то за умови запису через деканат, "
                    f"бо за замовчуванням доступно лише {format_credits(STANDARD_ANNUAL_CREDITS)}. "
                    f"Додайте щонайменше {format_credits(add)} кр. у цьому році, будь ласка, ми за вас переживаємо."
                ),
                field="items",
            )
        ], []
    if average > STANDARD_ANNUAL_CREDITS + 1e-9:
        return [], [
            Violation(
                code="HIGH_FUTURE_CREDITS_AVERAGE",
                message=(
                    f"На наступні роки доведеться набирати в середньому {format_credits(average)} кр. на рік, "
                    f"а доступно {format_credits(STANDARD_ANNUAL_CREDITS)} (понад це лише за дозволом деканату)."
                ),
                field="items",
            )
        ]
    return [], []


def required_document_years(academic_year: int, course_year: int) -> List[Tuple[int, int]]:
    """
    Пари (курс, навчальний рік) документів деканату, потрібних для плану на курс `course_year`:
    за кожен курс від 1 до `course_year` (попередні роки це історія, останній це нормативні дисципліни року плану).

    `course_year` приходить із запиту, тому межі перевіряємо тут, а цикл іде по сталому діапазону програми.
    """
    if not 1 <= course_year <= PROGRAM_YEARS:
        raise ValueError(f"Курс має бути від 1 до {PROGRAM_YEARS}, отримано {course_year}")
    return [
        (course, academic_year - (course_year - course))
        for course in range(1, PROGRAM_YEARS + 1)
        if course <= course_year
    ]


def check_required_documents(academic_year: int, course_year: int, available_years: Set[int]) -> List[Violation]:
    """Для плану потрібні розпізнані документи деканату за всі роки 1…курс; кажемо, за який саме немає."""
    violations = []
    for course, year in required_document_years(academic_year, course_year):
        if year in available_years:
            continue
        what = (
            "нормативні дисципліни цього року"
            if course == course_year
            else "історія навчання (пройдені дисципліни за той рік)"
        )
        violations.append(
            Violation(
                code="DEANERY_DOCUMENT_REQUIRED",
                message=(
                    f"Для плану на {course_year} курс потрібен документ деканату за {course} курс "
                    f"({year}/{year + 1} н. р.): {what}. Завантажте його в розділі «Документ деканату»."
                ),
                field="deanery_document",
            )
        )
    return violations
