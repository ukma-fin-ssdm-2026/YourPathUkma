"""Використання ШІ: Codex додав тести семестрових пропозицій; перевірка: pytest."""

from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from src.db.enums import Trimester
from src.services.plan_workload import semester_credits
from src.services.semester_offerings import available_offerings, validate_selection


def course(mode, semesters):
    return SimpleNamespace(semester_mode=mode, semesters=semesters, trimester=Trimester.AUTUMN, credits=3)


def test_multisemester_requires_classification():
    semesters = [
        {"season": "Осінь", "credits": 3, "weekly_hours": 2},
        {"season": "Весна", "credits": 4, "weekly_hours": 5},
    ]
    assert available_offerings(course("unknown", semesters)) == []
    assert [(o.trimester, o.credits) for o in available_offerings(course("alternatives", semesters))] == [
        (1, 3),
        (2, 4),
    ]


def test_legacy_and_incomplete_offerings():
    assert [(o.trimester, o.credits) for o in available_offerings(course("unknown", []))] == [(1, 3)]
    assert available_offerings(course("unknown", [{"season": "Осінь", "credits": None}])) == []
    assert semester_credits(course("unknown", []), 2) is None


def test_continuation_requires_every_semester_and_no_duplicates():
    c = course("continuation", [{"season": "Осінь", "credits": 3}, {"season": "Весна", "credits": 4}])
    assert validate_selection(c, [(1, 3), (2, 4)])
    assert not validate_selection(c, [(1, 3)])
    assert not validate_selection(c, [(1, 3), (1, 3)])
    assert not validate_selection(c, [(1, 3), (2, 3)])


def test_real_saz_fixture_preserves_all_credits_and_hours():
    from src.parser.parsers.catalog import CatalogParser

    fixture = Path(__file__).parent / "fixtures" / "saz" / "catalog_filtered_26.html"
    parsed = CatalogParser().parse(fixture.read_text(encoding="utf-8"))
    card = next(item for item in parsed.courses if item.saz_code == "365151")
    c = course("continuation", [asdict(semester) for semester in card.semesters])
    assert [(row.trimester, row.credits, row.weekly_hours) for row in available_offerings(c)] == [
        (1, 3, 2),
        (2, 4, 4),
        (3, 2, 4),
    ]
