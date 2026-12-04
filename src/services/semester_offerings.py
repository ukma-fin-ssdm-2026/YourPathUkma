"""Семестрові пропозиції з явно підтвердженою структурою.

Використання ШІ: Codex реалізував визначення пропозицій; перевірка: pytest.
"""

from dataclasses import dataclass

SEASONS = {"Осінь": 1, "Весна": 2, "Літо": 3}


@dataclass(frozen=True)
class Offering:
    trimester: int
    credits: float
    weekly_hours: float | None


def available_offerings(course):
    semesters = course.semesters or []
    if not semesters:
        return [Offering(course.trimester.number, float(course.credits), None)]
    if len(semesters) > 1 and course.semester_mode not in {"alternatives", "continuation"}:
        return []
    result = []
    for row in semesters:
        trimester, credits = SEASONS.get(row.get("season")), row.get("credits")
        if trimester is None or credits is None or credits <= 0:
            return []
        result.append(Offering(trimester, float(credits), row.get("weekly_hours")))
    return result if len({row.trimester for row in result}) == len(result) else []


def validate_selection(course, selected):
    offerings = {o.trimester: o.credits for o in available_offerings(course)}
    selected_trimesters = {trimester for trimester, _ in selected}
    if not offerings or len(selected) != len(selected_trimesters):
        return False
    if any(offerings.get(trimester) != credits for trimester, credits in selected):
        return False
    if course.semester_mode == "continuation":
        return selected_trimesters == set(offerings)
    return len(selected) == 1
