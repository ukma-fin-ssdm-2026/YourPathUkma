"""Classify credits using the student's program, independently of interest tags.

Використання ШІ: Codex відокремив категорії кредитів від напрямків.
"""

from ..db.base import normalize_text
from ..db.enums import AcademicCategory, CourseKind


def _program_name(name):
    return normalize_text(name.translate(str.maketrans("’`ʼ", "'''")))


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
    if getattr(course, "legacy_professional", False):
        return AcademicCategory.PROFESSIONAL
    return AcademicCategory.FREE_CHOICE
