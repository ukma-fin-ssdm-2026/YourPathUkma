"""Classify credits using the student's program, independently of interest tags.

Використання ШІ: Codex відокремив категорії кредитів від напрямків.
Для #289 Codex прибрав резервну категоризацію за старим прапорцем. Перевірка: pytest.
Додано вибірку та валідацію унікальних програм із САЗ (Antigravity, Gemini 4 Hydrogen). Перевірка: pytest.
"""

from sqlalchemy import select

from ..db.base import normalize_text
from ..db.enums import AcademicCategory, CourseKind, PublicationStatus
from ..db.models.catalog import Course


def _program_name(name):
    return normalize_text(name.translate(str.maketrans("’`ʼ", "'''")))


def _canonical_programs(db) -> dict[str, str]:
    rows = db.scalars(
        select(Course.program_categories).where(
            Course.publication_status == PublicationStatus.PUBLISHED,
            Course.program_categories.isnot(None),
        )
    ).all()
    programs: dict[str, str] = {}
    for rules in rows:
        for rule in rules or ():
            if not isinstance(rule, dict):
                continue
            raw = " ".join(str(rule.get("name") or "").split())
            if len(raw) < 2 or len(raw) > 150:
                continue
            key = _program_name(raw)
            if key and key not in programs:
                programs[key] = raw
    return programs


_UK_ALPHABET = {ch: i for i, ch in enumerate("абвгґдеєжзиіїйклмнопрстуфхцчшщьюя")}


def _uk_sort_key(name: str) -> tuple:
    return tuple((0, _UK_ALPHABET[ch]) if ch in _UK_ALPHABET else (1, ord(ch)) for ch in name.casefold())


def list_specialties(db) -> list[str]:
    """Return sorted unique program names extracted from published SAZ courses."""
    return sorted(_canonical_programs(db).values(), key=_uk_sort_key)


def resolve_specialty(db, specialty: str) -> str | None:
    """Match specialty against SAZ programs; allow raw text only when catalog has none."""
    programs = _canonical_programs(db)
    cleaned = " ".join(specialty.split())
    if not programs:
        return cleaned
    return programs.get(_program_name(cleaned))


def credit_category(course, specialty):
    if course.kind == CourseKind.NORMATIVE:
        return AcademicCategory.NORMATIVE
    rules = getattr(course, "program_categories", None) or []
    program = _program_name(specialty or "")
    if rules and program:
        categories = {normalize_text(rule["type"]) for rule in rules if _program_name(rule["name"]) == program}
        if any(category.startswith("обов") for category in categories):
            return AcademicCategory.NORMATIVE
        if any(category.startswith("проф") for category in categories):
            return AcademicCategory.PROFESSIONAL
    return AcademicCategory.FREE_CHOICE
