"""Completed courses shared by profile, plan validation and AI.

Використання ШІ: Codex додав читання зіставлених рядків старих PDF; перевірка: pytest.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.enums import AcademicCategory, RecordSource, Trimester
from ..db.models.deanery import DeaneryPlanDocument
from ..db.models.history import AcademicRecord

_CATEGORIES = frozenset(AcademicCategory)


@dataclass
class CompletedHistory:
    records: list[AcademicRecord]
    archived_courses: set[tuple[int, int]]


def load_completed_history(db: Session, student_id: int) -> CompletedHistory:
    records = list(db.scalars(select(AcademicRecord).where(AcademicRecord.student_id == student_id)))
    known = {(record.course_id, record.trimester.number) for record in records}
    archived_courses = {
        (record.academic_year, record.course_id)
        for record in records
        if record.source == RecordSource.DEANERY_DOCUMENT and record.course_id is not None
    }
    today = date.today()
    current_year = today.year - (today.month < 9)
    documents = db.scalars(
        select(DeaneryPlanDocument)
        .where(DeaneryPlanDocument.student_id == student_id, DeaneryPlanDocument.academic_year < current_year)
        .order_by(
            DeaneryPlanDocument.academic_year, DeaneryPlanDocument.uploaded_at.desc(), DeaneryPlanDocument.id.desc()
        )
    )

    seen_years: set[int] = set()
    for document in documents:
        year = document.academic_year
        if year in seen_years:
            continue
        seen_years.add(year)
        for row in document.parse_rows or []:
            course_id, trimester, credits = row.get("course_id"), row.get("trimester"), row.get("credits")
            key = (course_id, trimester)
            if row.get("error") or not course_id or trimester not in (1, 2, 3) or not credits:
                continue
            archived_courses.add((year, course_id))
            if key in known:
                continue
            category = row.get("category")
            if category is None and row.get("component", "normative") == "normative":
                category = AcademicCategory.NORMATIVE
            if category not in _CATEGORIES:
                continue
            known.add(key)
            # Старий документ може мати зіставлення без рядка в academic_records.
            records.append(
                AcademicRecord(
                    id=-len(records) - 1,
                    student_id=student_id,
                    academic_year=year,
                    course_year=1,
                    course_id=course_id,
                    title=row["raw_title"],
                    credits=credits,
                    trimester=Trimester.from_number(trimester),
                    category=AcademicCategory(category),
                    source=RecordSource.DEANERY_DOCUMENT,
                    verified=False,
                    document_id=document.id,
                    created_at=document.uploaded_at,
                )
            )
    return CompletedHistory(records, archived_courses)
