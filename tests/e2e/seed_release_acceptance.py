"""Seed a disposable PostgreSQL database for the browser scenario.

Використання ШІ: Codex підготував дані браузерного сценарію #299.
Перевірка: Ruff. Команда браузерного прогону — у workflow Release acceptance E2E.
"""

import json
import os
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from src.api.auth_service import create_refresh_token
from src.api.routes.auth import REFRESH_COOKIE, REFRESH_COOKIE_PATH
from src.db.enums import DocumentMimeType, DocumentParseStatus, Trimester, UserRole
from src.db.models.deanery import DeaneryPlanDocument, NormativeCourseEntry
from src.db.models.users import StudentProfile, User
from src.db.session import session_factory

ACADEMIC_YEAR = 2027
DEMO_SPECIALTY = "Інженерія програмного забезпечення"
NORMATIVE_TITLE = "Алгоритми та структури даних"


def seed_student(db: Session) -> str:
    identity = uuid4().hex
    student = User(
        ms_oid=identity,
        ms_tid="release-e2e",
        email=f"e2e-{identity}@ukma.edu.ua",
        full_name="Студент E2E",
        role=UserRole.STUDENT,
        student_profile=StudentProfile(),
    )
    db.add(student)
    db.flush()

    content = b"Parsed deanery document fixture for the plan lifecycle"
    db.add(
        DeaneryPlanDocument(
            student_id=student.id,
            academic_year=ACADEMIC_YEAR,
            content=content,
            size_bytes=len(content),
            original_filename="fixture.pdf",
            mime_type=DocumentMimeType.PDF,
            sha256=sha256(content).hexdigest(),
            parse_status=DocumentParseStatus.PARSED,
            normative_courses=[
                NormativeCourseEntry(
                    course_id=301,
                    raw_title=NORMATIVE_TITLE,
                    credits=6,
                    weekly_hours=3,
                    trimester=Trimester.AUTUMN,
                )
            ],
        )
    )
    return create_refresh_token(db, student.id)


def main() -> None:
    url = make_url(os.environ["DATABASE_URL"])
    if (
        os.environ.get("APP_ENV") != "test"
        or url.get_backend_name() != "postgresql"
        or url.host != "127.0.0.1"
        or url.database != "yourpath_e2e"
    ):
        raise SystemExit("Use an isolated loopback PostgreSQL database named yourpath_e2e with APP_ENV=test.")

    with session_factory()() as db:
        version = db.execute(text("SHOW server_version_num")).scalar_one()
        if int(version) // 10_000 != 16:
            raise SystemExit("The acceptance test requires PostgreSQL 16.")

        token = seed_student(db)
        db.commit()

    print(
        json.dumps(
            {
                "year": ACADEMIC_YEAR,
                "specialty": DEMO_SPECIALTY,
                "cookie": {"name": REFRESH_COOKIE, "value": token, "path": REFRESH_COOKIE_PATH},
            }
        )
    )


if __name__ == "__main__":
    main()
