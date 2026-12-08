"""
Спільне налаштування тестів: окрема тестова БД зі свіжою схемою і демо-даними на кожен запуск pytest.

TEST_DATABASE_URL — тестова БД (у CI це PostgreSQL). Без неї використовується тимчасовий файл SQLite.
DATABASE_URL розробника тести навмисно не використовують: схема перед запуском видаляється.

Використання ШІ: файл створено за допомогою Claude (Claude Code). Перевірка: pytest на SQLite і PostgreSQL.
"""

import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

_TEST_DB_URL = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{Path(tempfile.mkdtemp()) / 'test.sqlite'}"
os.environ["DATABASE_URL"] = _TEST_DB_URL
# Локальний .env розробника (MS_*, ALLOWED_REDIRECT_URIS…) не має потрапляти в тести
os.environ["SKIP_DOTENV"] = "1"

os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-123456")
os.environ["SAZ_AUTORUN"] = "0"  # тести не запускають живий парсер САЗ у фоні
os.environ["AI_AUTORUN"] = "0"  # тести API не запускають живий AI у фоні
# Більшість тестів будує плани без документів деканату; вимогу вмикають окремі тести
# (tests/test_year_credit_planning.py, tests/test_release_acceptance_data.py)
os.environ["DEANERY_DOCUMENTS_REQUIRED"] = "0"
# Локальна збірка frontend/dist не має підміняти 404 API сторінкою SPA в тестах
os.environ["FRONTEND_DIST"] = str(Path(tempfile.gettempdir()) / "no-frontend-dist")
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from src.api.common import get_current_student_id  # noqa: E402
from src.api.main import app  # noqa: E402
from src.api.rate_limiter import deanery_upload_limiter, global_rate_limiter  # noqa: E402
from src.api.tokens import issue_access_token  # noqa: E402
from src.db import enums as db_enums  # noqa: E402
from src.db.migrate import downgrade_base, upgrade_head  # noqa: E402
from src.db.seed import seed_demo_data  # noqa: E402
from src.db.session import session_factory  # noqa: E402


@pytest.fixture(autouse=True)
def reset_rate_limiters():
    """Скидає лічильники rate limiter перед кожним тестом, щоб тести не впливали один на одного."""
    global_rate_limiter.reset()
    deanery_upload_limiter.reset()
    yield
    global_rate_limiter.reset()
    deanery_upload_limiter.reset()


@pytest.fixture(autouse=True)
def override_auth_dependency(request):
    """Автоматично авторизує тестового студента (ID 42 з seed.py) для всіх тестів,
    окрім тих, що явно тестують відсутність/невалідність токена.
    """
    if (
        "requires_auth" in request.node.name
        or "blank_token" in request.node.name
        or "dev_mode_ignored" in request.node.name
    ):
        yield
        return

    app.dependency_overrides[get_current_student_id] = lambda: 42
    yield
    app.dependency_overrides.pop(get_current_student_id, None)


@pytest.fixture
def auth_headers():
    def factory(user_id: int = 42, role: str = "student"):
        return {"Authorization": f"Bearer {issue_access_token(user_id, role)}"}

    return factory


@pytest.fixture(scope="session", autouse=True)
def test_database():
    downgrade_base()
    upgrade_head()
    with session_factory()() as db:
        seed_demo_data(db)
        db.commit()
    yield _TEST_DB_URL


@pytest.fixture
def fake_session():
    """Підроблена сесія БД: spec=Session не дозволяє викликати методи, яких у Session немає."""
    return MagicMock(spec=Session)


@pytest.fixture
def preserve_program_categories():
    """Використання ШІ: Codex відновлює фікстури #289 після тестових відкатів схеми. Перевірка: pytest."""
    from sqlalchemy import select

    from src.db.models.catalog import Course

    with session_factory()() as db:
        categories = db.execute(select(Course.id, Course.program_categories)).all()
    yield
    with session_factory()() as db:
        for course_id, program_categories in categories:
            course = db.get(Course, course_id)
            course.program_categories = program_categories
        db.commit()


@pytest.fixture
def make_item():
    """Фабрика елементів модерації без БД: зміни за замовчуванням можна перевизначити іменованими аргументами."""

    def factory(**overrides):
        data = {
            "id": 1,
            "change_type": db_enums.ModerationChangeType.UPDATE,
            "payload": {},
            "course_id": 7,
            "sync_job_id": 3,
        }
        data.update(overrides)
        return SimpleNamespace(**data)

    return factory


@pytest.fixture
def admin_client():
    """TestClient від імені адміністратора із seed (id 1); перевизначення залежності знімається після тесту."""
    app.dependency_overrides[get_current_student_id] = lambda: 1
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides[get_current_student_id] = lambda: 42


@pytest.fixture
def verified_deanery_document():
    """Використання ШІ: фікстура чинного документа для регресій подання #290."""
    from src.db.models.catalog import Course
    from src.db.models.deanery import DeaneryPlanDocument, NormativeCourseEntry

    created = []

    def create(year, student_id=42):
        with session_factory()() as db:
            course = Course(
                saz_code=f"test-deanery-{student_id}-{year}",
                title="Обов’язкова дисципліна",
                title_normalized="обов’язкова дисципліна",
                credits=4,
                recommended_year=2,
                trimester=db_enums.Trimester.SPRING,
                kind=db_enums.CourseKind.NORMATIVE,
            )
            db.add(course)
            db.flush()
            document = DeaneryPlanDocument(
                student_id=student_id,
                academic_year=year,
                content=b"test",
                size_bytes=4,
                original_filename="fixture.pdf",
                mime_type=db_enums.DocumentMimeType.PDF,
                sha256="a" * 64,
                parse_status=db_enums.DocumentParseStatus.PARSED,
                parse_rows=[{"course_id": course.id}],
                normative_courses=[
                    NormativeCourseEntry(
                        course_id=course.id,
                        raw_title="Обов’язкова дисципліна",
                        credits=4,
                        weekly_hours=0,
                        trimester=db_enums.Trimester.SPRING,
                    )
                ],
            )
            db.add(document)
            db.flush()
            created.append((document.id, course.id))
            db.commit()
            return document.id

    yield create

    with session_factory()() as db:
        for document_id, course_id in created:
            doc = db.get(DeaneryPlanDocument, document_id)
            if doc:
                db.delete(doc)
                db.flush()
            course = db.get(Course, course_id)
            if course:
                db.delete(course)
        db.commit()
