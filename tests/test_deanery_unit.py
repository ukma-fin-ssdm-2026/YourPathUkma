"""Deanery service regressions.

Використання ШІ: Codex замінив тести заглушки регресіями обробки #290.
"""

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.api.routes import deanery
from src.api.routes.deanery import current_academic_year
from src.db.enums import Trimester
from src.services.deanery_parser import ParsedRow


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2026, 8, 31), 2025),
        (date(2026, 9, 1), 2026),
        (date(2026, 12, 31), 2026),
        (date(2027, 1, 1), 2026),
    ],
)
def test_current_academic_year_changes_on_first_of_september(today, expected):
    assert current_academic_year(today) == expected


def test_current_academic_year_uses_system_date_by_default():
    with patch.object(deanery, "date") as fake_date:
        fake_date.today.return_value = date(2030, 10, 5)
        assert current_academic_year() == 2030


def test_match_rows_reports_unknown_and_duplicate_offerings(fake_session):
    course = SimpleNamespace(
        id=1,
        title_normalized="дисципліна",
        semesters=None,
        trimester=Trimester.from_number(1),
        credits=3,
        directions=[],
        title="Дисципліна",
        saz_code="D1",
        course_instructors=[],
    )
    fake_session.scalars.return_value = [course]
    rows = [
        ParsedRow("Дисципліна", 1, 3, 0, "first"),
        ParsedRow("Дисципліна", 1, 3, 0, "second"),
        ParsedRow("Інша", 3, 3, 0, "third"),
    ]
    results = deanery._match_rows(fake_session, rows)
    assert results[0]["course_id"] == 1
    assert results[1]["error"] == "Дисципліна повторюється в цьому триместрі"
    assert results[2]["error"] == "Не знайдено в каталозі САЗ для цього триместру"


def test_catalog_credit_mismatch_keeps_document_credits_and_unique_link(fake_session):
    course = SimpleNamespace(
        id=1,
        title="Дисципліна",
        title_normalized="дисципліна",
        saz_code="D1",
        semesters=None,
        trimester=Trimester.from_number(1),
        credits=6,
        directions=[],
        course_instructors=[],
    )
    fake_session.scalars.return_value = [course]
    (result,) = deanery._match_rows(fake_session, [ParsedRow("Дисципліна", 1, 5, 0, "row")])
    assert result["course_id"] == 1
    assert result["credits"] == 5
    assert result["catalog_credits"] == 6
    assert result["warning"] and not result["error"]
