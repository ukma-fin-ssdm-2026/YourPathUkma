"""Тести довідника спеціальностей із каталогу САЗ та валідації при виборі.

Використання ШІ: тести додано агентом (Antigravity, Gemini 4 Hydrogen). Перевірка: pytest / unit-тест.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.db.base import Base
from src.db.enums import CourseKind, PublicationStatus, Trimester
from src.db.models.catalog import Course
from src.services.course_classification import list_specialties, resolve_specialty


def _make_db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine)


def _add_course(db: Session, code: str, program_categories, status=PublicationStatus.PUBLISHED) -> None:
    db.add(
        Course(
            saz_code=code,
            title=f"Course {code}",
            title_normalized=f"course {code.lower()}",
            credits=3.0,
            trimester=Trimester.AUTUMN,
            recommended_year=2,
            kind=CourseKind.ELECTIVE,
            publication_status=status,
            program_categories=program_categories,
        )
    )
    db.commit()


def test_list_specialties_deduplicates_apostrophes_and_ignores_drafts():
    with _make_db() as db:
        _add_course(
            db,
            "CS-1",
            [
                {"name": "Комп’ютерні  науки", "type": "Професійно-орієнтована"},
                {"name": "Прикладна математика", "type": "Обов`язкова"},
            ],
        )
        _add_course(
            db,
            "CS-2",
            [
                {"name": "Комп'ютерні науки", "type": "Обов`язкова"},
                {"name": "Інженерія програмного забезпечення", "type": "Професійно-орієнтована"},
            ],
        )
        _add_course(
            db,
            "DRAFT-1",
            [{"name": "Прихована програма", "type": "Професійно-орієнтована"}],
            status=PublicationStatus.ARCHIVED,
        )

        result = list_specialties(db)
        assert result == [
            "Інженерія програмного забезпечення",
            "Комп’ютерні науки",
            "Прикладна математика",
        ]


def test_resolve_specialty_matches_canonical_or_rejects_unknown():
    with _make_db() as db:
        # Empty catalog falls back to cleaned raw text
        assert resolve_specialty(db, "  Комп'ютерні науки  ") == "Комп'ютерні науки"

        _add_course(db, "CS-1", [{"name": "Комп’ютерні науки", "type": "Професійно-орієнтована"}])
        assert resolve_specialty(db, "комп`ютерні   науки") == "Комп’ютерні науки"
        assert resolve_specialty(db, "Неіснуюча програма") is None
