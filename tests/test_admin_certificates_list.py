"""
GET /admin/certificate-programs (#321): приховані програми, entry_id, статус звірки й кандидати.

Використання ШІ: файл створено за допомогою Claude Code (Anthropic). Перевірка: pytest, ruff.
"""

import uuid

from sqlalchemy import delete

from src.db import enums as db_enums
from src.db.models.catalog import CertificateProgram, CertificateProgramCourse, Course
from src.db.session import session_factory


def _course(db, title):
    course = Course(
        saz_code=f"T321-{uuid.uuid4().hex[:8]}",
        title=title,
        title_normalized=title.casefold(),
        credits=5.0,
        trimester=db_enums.Trimester.AUTUMN,
        recommended_year=2,
        kind=db_enums.CourseKind.ELECTIVE,
        publication_status=db_enums.PublicationStatus.PUBLISHED,
    )
    db.add(course)
    db.flush()
    return course


def test_student_cannot_list_admin_certificate_programs():
    from fastapi.testclient import TestClient

    from src.api.main import app

    response = TestClient(app).get("/api/v1/admin/certificate-programs", headers={"Authorization": "Bearer test"})
    assert response.status_code == 403


def test_admin_list_shows_hidden_programs_entries_and_match_statuses(admin_client):
    marker = uuid.uuid4().hex[:6]
    with session_factory()() as db:
        linked = _course(db, f"Бази даних {marker}")
        near = _course(db, f"Хмарні обчислення {marker}")
        program = CertificateProgram(
            title=f"Прихована {marker}",
            source_url="https://example.org/p",
            hidden=True,
            availability=db_enums.CertificateAvailability.UNAVAILABLE,
            direction_ids=[],
        )
        program.courses = [
            CertificateProgramCourse(raw_title=f"Бази даних {marker}", course_id=linked.id),
            CertificateProgramCourse(raw_title=f"Хмарні обчислення {marker} (курс)", course_id=None),
            CertificateProgramCourse(raw_title=f"Зовсім нова {uuid.uuid4().hex}", course_id=None),
        ]
        db.add(program)
        db.commit()
        program_id, linked_id, near_id = program.id, linked.id, near.id

    try:
        response = admin_client.get("/api/v1/admin/certificate-programs")
        assert response.status_code == 200, response.text
        found = next(p for p in response.json()["certificate_programs"] if p["id"] == program_id)
        assert found["hidden"] is True
        assert found["course_count"] == 3
        assert found["unmatched_count"] == 2
        by_status = {e["match_status"]: e for e in found["courses"]}
        assert by_status["matched"]["course_id"] == linked_id
        assert by_status["matched"]["course_title"] == f"Бази даних {marker}"
        assert by_status["ambiguous"]["candidates"][0]["id"] == near_id
        assert by_status["not_found"]["candidates"] == []
        assert all(isinstance(e["id"], int) for e in found["courses"])
    finally:
        with session_factory()() as db:
            db.execute(delete(CertificateProgram).where(CertificateProgram.id == program_id))
            db.execute(delete(Course).where(Course.id.in_([linked_id, near_id])))
            db.commit()
