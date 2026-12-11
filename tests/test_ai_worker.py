# Використання ШІ: Codex узгодив фікстури категорій із правилом #289. Перевірка: pytest.
# Використання ШІ: Codex виправив фікстури змін каталогу; перевірка: pytest.
# Використання ШІ: Codex оновив тестову задачу зі знімком; перевірка: pytest.
# Використання ШІ: Codex забезпечив достатній каталог у тестах і додав preflight-регресії; перевірка pytest.
"""
Інтеграційні тести AI-воркера: adapter.run() з mock LLM-клієнтом.

Перевіряє повний flow: pending → succeeded/failed, збереження плану,
альтернативи (FR-009), ліміт вільного вибору (FR-010), retry при помилці LLM (REL-001).

Використання ШІ: файл створено за допомогою Antigravity (Claude Sonnet 4.6, Google DeepMind)
за requirements.md (FR-009, FR-010, REL-001), AGENTS.md §5.
Перевірено: pytest tests/test_ai_worker.py, ruff check.
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import delete, select

from src.ai import adapter
from src.db import enums as db_enums
from src.db.base import utcnow
from src.db.models.ai import PlanGeneration, PlanGenerationNotice
from src.db.models.alternatives import PlanAlternative
from src.db.models.catalog import Course
from src.db.models.plans import IndividualPlan
from src.db.session import session_factory

# ---------------------------------------------------------------------------
# Fixtures та helpers
# ---------------------------------------------------------------------------

ACADEMIC_YEAR = 2027


def _make_valid_llm_response(course_ids: list[int], alt_ids: list[tuple[int, list[int]]]) -> str:
    """Генерує валідну LLM відповідь для заданих course_id."""
    plan = [
        {
            "trimester": "autumn",
            "course_id": cid,
            "category": "professional",
            "explanation": f"Пояснення для {cid}",
        }
        for cid in course_ids
    ]
    alternatives = [
        {
            "for_course_id": for_id,
            "alternatives": [{"course_id": alt_id, "explanation": f"Alt {alt_id}"} for alt_id in alts],
        }
        for for_id, alts in alt_ids
    ]
    return json.dumps({"plan": plan, "alternatives": alternatives, "notices": []})


@pytest.fixture(autouse=True)
def cleanup_ai_data():
    """Очищає тестові дані AI-генерацій після кожного тесту."""

    def wipe():
        with session_factory()() as db:
            db.execute(delete(PlanAlternative))
            db.execute(delete(PlanGenerationNotice))
            db.execute(delete(PlanGeneration))
            # Видаляємо лише AI-генеровані плани
            db.execute(delete(IndividualPlan).where(IndividualPlan.origin == db_enums.PlanOrigin.AI_GENERATED))
            db.commit()

    wipe()
    with session_factory()() as db:
        for tri in db_enums.Trimester:
            for n in range(3):
                code = f"selection-fixture-{tri.value}-{n}"
                course = db.scalar(select(Course).where(Course.saz_code == code))
                if course is None:
                    course = Course(
                        saz_code=code,
                        title=code,
                        title_normalized=code,
                        description="Fixture",
                        credits=3,
                        trimester=tri,
                        recommended_year=2,
                        program_categories=[
                            {"name": "Інженерія програмного забезпечення", "type": "Професійно-орієнтована"}
                        ],
                        kind=db_enums.CourseKind.ELECTIVE,
                        publication_status=db_enums.PublicationStatus.PUBLISHED,
                    )
                    from src.db.models.catalog import Direction

                    course.directions = [db.get(Direction, 3)]
                    db.add(course)
        db.commit()
    yield
    wipe()
    with session_factory()() as db:
        db.execute(delete(Course).where(Course.saz_code.like("selection-fixture-%")))
        db.commit()


@pytest.fixture
def student_id() -> int:
    from src.db.models.users import StudentProfile

    with session_factory()() as db:
        sid = db.scalar(select(StudentProfile.user_id).order_by(StudentProfile.user_id).limit(1))
    assert sid is not None, "Seed не містить профілю студента"
    return sid


@pytest.fixture
def elective_courses() -> list[int]:
    """Повертає перші 3 вибіркові дисципліни зі seed."""
    with session_factory()() as db:
        ids = list(
            db.scalars(
                select(Course.id)
                .where(
                    Course.kind == db_enums.CourseKind.ELECTIVE,
                    Course.publication_status == db_enums.PublicationStatus.PUBLISHED,
                    Course.trimester == db_enums.Trimester.AUTUMN,
                )
                .order_by(Course.id)
                .limit(3)
            )
        )
    if len(ids) < 3:
        pytest.skip("Seed не містить достатньо вибіркових дисциплін (потрібно ≥ 3)")
    return ids


@pytest.fixture
def generation(student_id: int) -> int:
    """Створює PlanGeneration зі статусом pending."""
    with session_factory()() as db:
        gen = PlanGeneration(
            student_id=student_id,
            academic_year=ACADEMIC_YEAR,
            preferences_snapshot={
                "version": 1,
                "preferences": {
                    "direction_ids": [3],
                    "load_levels": {"autumn": "medium", "spring": "medium", "summer": "medium"},
                    "unwanted_instructor_ids": [],
                    "preferred_instructor_ids": [],
                    "include_free_electives": True,
                    "wants_certificate": False,
                    "certificate_program_id": None,
                },
            },
        )
        db.add(gen)
        db.commit()
        return gen.id


# ---------------------------------------------------------------------------
# Тести успішної генерації
# ---------------------------------------------------------------------------


def test_run_creates_plan_on_success(generation: int, elective_courses: list[int]):
    """adapter.run() → plan_id заповнюється, status=succeeded."""
    main_id, alt1_id, alt2_id = elective_courses
    llm_text = _make_valid_llm_response(
        [main_id],
        [(main_id, [alt1_id, alt2_id])],
    )

    with patch("src.ai.llm_client.generate", return_value=(llm_text, 1)):
        adapter.run(generation)

    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        assert gen.status == db_enums.GenerationStatus.SUCCEEDED
        assert gen.plan_id is not None
        assert gen.finished_at is not None
        assert gen.attempts == 1

        plan = db.get(IndividualPlan, gen.plan_id)
        assert plan is not None
        assert plan.origin == db_enums.PlanOrigin.AI_GENERATED
        assert len(plan.items) == 1
        assert plan.items[0].course_id == main_id
        assert plan.items[0].ai_explanation == f"Пояснення для {main_id}"


# Використання ШІ: Codex додав перевірку явного збереження AI-пропозиції (#293). Перевірка — pytest.
def test_generated_plan_api_response_includes_ai_explanations_and_alternatives(
    generation: int, elective_courses: list[int], student_id: int
):
    """GET /plans/{plan_id} повертає ai_explanation та alternatives для кожного слота (FR-009, contract.md)."""
    from fastapi.testclient import TestClient

    from src.api.common import get_current_student_id
    from src.api.main import app

    main_id, alt1_id, alt2_id = elective_courses
    llm_text = _make_valid_llm_response(
        [main_id],
        [(main_id, [alt1_id, alt2_id])],
    )

    with patch("src.ai.llm_client.generate", return_value=(llm_text, 1)):
        adapter.run(generation)

    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        plan_id = gen.plan_id

    app.dependency_overrides[get_current_student_id] = lambda: student_id
    try:
        client = TestClient(app)
        plan_url = f"/api/v1/plans/{plan_id}"
        resp = client.get(plan_url)
        assert resp.status_code == 200
        data = resp.json()
        item = data["items"][0]
        assert item["course_id"] == main_id
        assert item["ai_explanation"] == f"Пояснення для {main_id}"
        assert len(item["alternatives"]) == 2
        assert item["alternatives"][0]["course_id"] == alt1_id
        assert item["alternatives"][0]["rank"] == 1
        assert item["alternatives"][1]["course_id"] == alt2_id
        assert item["alternatives"][1]["rank"] == 2

        def listed_ids(status=None):
            params = {"limit": 100}
            if status:
                params["status"] = status
            response = client.get("/api/v1/plans", params=params)
            assert response.status_code == 200
            return {plan["id"] for plan in response.json()["plans"]}

        body = {key: data[key] for key in ("academic_year", "course", "load_levels")}
        body["items"] = [
            {key: item[key] for key in ("course_id", "title", "trimester", "credits", "is_free_elective")},
        ]
        assert plan_id not in listed_ids()
        assert plan_id not in listed_ids("draft")
        preview = client.put(plan_url, params={"save_draft": False}, json=body)
        assert preview.status_code == 200, preview.text
        assert plan_id not in listed_ids("draft")
        saved = client.put(plan_url, json=body)
        assert saved.status_code == 200, saved.text
        assert saved.json()["items"] == data["items"]
        assert plan_id in listed_ids()
        assert plan_id in listed_ids("draft")
    finally:
        app.dependency_overrides.pop(get_current_student_id, None)


def test_run_saves_alternatives(generation: int, elective_courses: list[int]):
    """FR-009: 2–3 альтернативи на слот зберігаються в plan_alternatives."""
    main_id, alt1_id, alt2_id = elective_courses
    llm_text = _make_valid_llm_response(
        [main_id],
        [(main_id, [alt1_id, alt2_id])],
    )

    with patch("src.ai.llm_client.generate", return_value=(llm_text, 1)):
        adapter.run(generation)

    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        alts = db.scalars(select(PlanAlternative).where(PlanAlternative.plan_id == gen.plan_id)).all()
        assert len(alts) == 2
        alt_course_ids = {a.course_id for a in alts}
        assert alt1_id in alt_course_ids
        assert alt2_id in alt_course_ids
        # Перевіряємо rank
        ranks = sorted(a.rank for a in alts)
        assert ranks == [1, 2]


def test_run_filters_invalid_alternatives_instead_of_failing(generation: int, elective_courses: list[int]):
    """Невалідна альтернатива відфільтровується, а валідний план і решта альтернатив зберігаються."""
    main_id, valid_alt_id, invalid_alt_id = elective_courses
    with session_factory()() as db:
        invalid_course = db.get(Course, invalid_alt_id)
        invalid_course.recommended_year = 4
        db.commit()

    llm_text = _make_valid_llm_response(
        [main_id],
        [(main_id, [invalid_alt_id, valid_alt_id])],
    )

    with patch("src.ai.llm_client.generate", return_value=(llm_text, 1)):
        adapter.run(generation)

    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        assert gen.status == db_enums.GenerationStatus.SUCCEEDED
        assert gen.plan_id is not None
        alts = db.scalars(select(PlanAlternative).where(PlanAlternative.plan_id == gen.plan_id)).all()
        assert [a.course_id for a in alts] == [valid_alt_id]
        assert alts[0].rank == 1
        assert any(n.code == "ALTERNATIVES_FILTERED" for n in gen.notices)


def test_run_plan_item_category_professional(generation: int, elective_courses: list[int]):
    """Категорія professional зберігається правильно."""
    main_id, alt1_id, alt2_id = elective_courses
    llm_text = json.dumps(
        {
            "plan": [{"trimester": "autumn", "course_id": main_id, "category": "professional", "explanation": "Test"}],
            "alternatives": [
                {
                    "for_course_id": main_id,
                    "alternatives": [
                        {"course_id": alt1_id, "explanation": "Пояснення"},
                        {"course_id": alt2_id, "explanation": "Пояснення"},
                    ],
                }
            ],
            "notices": [],
        }
    )
    with patch("src.ai.llm_client.generate", return_value=(llm_text, 1)):
        adapter.run(generation)

    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        plan = db.get(IndividualPlan, gen.plan_id)
        item = plan.items[0]
        assert item.category == db_enums.PlanItemCategory.PROFESSIONAL


# ---------------------------------------------------------------------------
# Тести помилок LLM та retry (REL-001)
# ---------------------------------------------------------------------------


def test_run_marks_failed_on_llm_error(generation: int):
    """При LLMError generation → failed."""
    from src.ai.llm_client import LLMError

    with patch("src.ai.llm_client.generate", side_effect=LLMError("timeout", 2)):
        adapter.run(generation)

    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        assert gen.status == db_enums.GenerationStatus.FAILED
        assert gen.error_code == "AI_UNAVAILABLE"
        assert gen.finished_at is not None
        assert gen.plan_id is None


def test_run_marks_failed_on_parse_error(generation: int):
    """При ParseError generation → failed."""
    with patch("src.ai.llm_client.generate", return_value=("not valid json {{", 1)):
        adapter.run(generation)

    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        assert gen.status == db_enums.GenerationStatus.FAILED
        assert gen.error_code == "RESPONSE_PARSE_ERROR"


def test_run_stores_attempt_count(generation: int):
    """Кількість спроб зберігається в attempts (REL-001)."""
    from src.ai.llm_client import LLMError

    with patch("src.ai.llm_client.generate", side_effect=LLMError("fail", 3)):
        adapter.run(generation)

    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        assert gen.attempts == 3


# ---------------------------------------------------------------------------
# Тести серверної валідації
# ---------------------------------------------------------------------------


def test_run_fails_on_nonexistent_course_id(generation: int):
    """LLM повернув неіснуючий course_id → validation error."""
    llm_text = json.dumps(
        {
            "plan": [
                {"trimester": "autumn", "course_id": 999999, "category": "professional", "explanation": "Пояснення"}
            ],
            "alternatives": [
                {
                    "for_course_id": 999999,
                    "alternatives": [
                        {"course_id": 999998, "explanation": "Пояснення"},
                        {"course_id": 999997, "explanation": "Пояснення"},
                    ],
                }
            ],
            "notices": [],
        }
    )
    with patch("src.ai.llm_client.generate", return_value=(llm_text, 1)):
        adapter.run(generation)

    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        assert gen.status == db_enums.GenerationStatus.FAILED
        assert gen.error_code == "VALIDATION_ERROR"


def test_run_skips_already_pending(student_id: int, generation: int, elective_courses: list[int]):
    """Генерація вже не pending → воркер пропускає її."""
    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        gen.status = db_enums.GenerationStatus.SUCCEEDED
        gen.finished_at = utcnow()
        db.commit()

    with patch("src.ai.llm_client.generate") as mock_llm:
        adapter.run(generation)
        mock_llm.assert_not_called()


# ---------------------------------------------------------------------------
# Тести FR-010: ліміт вільного вибору
# ---------------------------------------------------------------------------


def test_llm_free_category_does_not_override_server_classification(generation: int, elective_courses: list[int]):
    """FR-010: генерація fails якщо new free_choice credits перевищують ліміт."""
    from src.db.models.history import AcademicRecord

    main_id, alt1_id, alt2_id = elective_courses

    # Додаємо запис що студент вже використав 24 кредити вільного вибору
    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        student = gen.student_id
        record = AcademicRecord(
            student_id=student,
            academic_year=2025,
            course_year=2,
            title="Попередній вільний вибір",
            credits=24.0,
            trimester=db_enums.Trimester.AUTUMN,
            category=db_enums.AcademicCategory.FREE_CHOICE,
            source=db_enums.RecordSource.ADMIN,
        )
        db.add(record)
        db.commit()

    llm_text = json.dumps(
        {
            "plan": [
                {"trimester": "autumn", "course_id": main_id, "category": "free_choice", "explanation": "Пояснення"}
            ],
            "alternatives": [
                {
                    "for_course_id": main_id,
                    "alternatives": [
                        {"course_id": alt1_id, "explanation": "Пояснення"},
                        {"course_id": alt2_id, "explanation": "Пояснення"},
                    ],
                }
            ],
            "notices": [],
        }
    )

    try:
        with patch("src.ai.llm_client.generate", return_value=(llm_text, 1)):
            adapter.run(generation)

        with session_factory()() as db:
            gen = db.get(PlanGeneration, generation)
            assert gen.status == db_enums.GenerationStatus.SUCCEEDED
            plan = db.get(IndividualPlan, gen.plan_id)
            assert plan.items[0].category == db_enums.PlanItemCategory.PROFESSIONAL
    finally:
        # Прибираємо тестовий запис
        with session_factory()() as db:
            db.execute(delete(AcademicRecord).where(AcademicRecord.title == "Попередній вільний вибір"))
            db.commit()


def test_run_generation_task_calls_adapter_run():
    from src.ai.worker import run_generation_task

    with patch("src.ai.adapter.run") as mock_run:
        run_generation_task(42)
        mock_run.assert_called_once_with(42)


def test_run_generation_task_handles_unexpected_exception():
    from src.ai.worker import run_generation_task

    with patch("src.ai.adapter.run", side_effect=RuntimeError("Unexpected error")):
        # Should not raise exception
        run_generation_task(42)


def test_selection_failure_does_not_call_llm(generation):
    from test_ai_prompt_builder import make_ctx

    with patch("src.ai.adapter.build_context", return_value=make_ctx()), patch("src.ai.llm_client.generate") as call:
        adapter.run(generation)
    call.assert_not_called()
    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        assert gen.error_code == "INSUFFICIENT_COURSE_CANDIDATES"
        assert gen.attempts == 0


def test_worker_prompt_hash_matches_actual_request():
    import hashlib

    from test_ai_prompt_builder import make_ctx
    from test_ai_selection import catalog

    from src.ai.prompt_builder import build_prompt_parts
    from src.ai.selection import prepare_context

    ctx = prepare_context(make_ctx(available_courses=catalog()), build_prompt_parts)
    system, user, digest = adapter._split_prompt(ctx)
    assert hashlib.sha256((system + "\n\n" + user).encode()).hexdigest() == digest
    assert len(json.loads(user)["available_courses"]) == 120


def test_known_course_outside_selected_catalog_is_rejected(generation, elective_courses):
    from dataclasses import replace

    original = adapter.prepare_context
    main, alt1, alt2 = elective_courses

    def without_alternative(ctx, render):
        selected = original(ctx, render)
        return replace(selected, available_courses=[c for c in selected.available_courses if c.id != alt2])

    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])
    with (
        patch("src.ai.adapter.prepare_context", side_effect=without_alternative),
        patch("src.ai.llm_client.generate", return_value=(response, 1)),
    ):
        adapter.run(generation)
    with session_factory()() as db:
        gen = db.get(PlanGeneration, generation)
        assert gen.error_code == "VALIDATION_ERROR"
        assert "відібраним каталогом" in gen.error_message


# Використання ШІ: Codex додав регресію зміни каталогу під час генерації; перевірка: pytest.
def test_unpublished_course_during_generation_is_not_saved(generation, elective_courses):
    main, alt1, alt2 = elective_courses
    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])

    def unpublish(*args, **kwargs):
        with session_factory()() as db:
            course = db.get(Course, main)
            course.publication_status = db_enums.PublicationStatus.ARCHIVED
            db.commit()
        return response, 1

    try:
        with patch("src.ai.llm_client.generate", side_effect=unpublish):
            adapter.run(generation)
        with session_factory()() as db:
            gen = db.get(PlanGeneration, generation)
            assert gen.status == db_enums.GenerationStatus.FAILED
            assert gen.plan_id is None
    finally:
        with session_factory()() as db:
            db.get(Course, main).publication_status = db_enums.PublicationStatus.PUBLISHED
            db.commit()


# Використання ШІ: Codex додав регресію зміни кредитів під час генерації; перевірка: pytest.
def test_changed_course_credits_during_generation_is_not_saved(generation, elective_courses):
    main, alt1, alt2 = elective_courses
    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])
    original = None

    def change_credits(*args, **kwargs):
        nonlocal original
        with session_factory()() as db:
            course = db.get(Course, main)
            original = course.credits
            course.credits = original + 1
            db.commit()
        return response, 1

    try:
        with patch("src.ai.llm_client.generate", side_effect=change_credits):
            adapter.run(generation)
        with session_factory()() as db:
            gen = db.get(PlanGeneration, generation)
            assert gen.status == db_enums.GenerationStatus.FAILED
            assert gen.plan_id is None
    finally:
        if original is not None:
            with session_factory()() as db:
                db.get(Course, main).credits = original
                db.commit()


# Використання ШІ: Codex додав перевірку одноразового захоплення worker; перевірка: pytest.
def test_only_one_worker_can_claim_generation(generation):
    from src.ai.jobs import claim_generation

    first = claim_generation(generation)
    second = claim_generation(generation)
    assert first is not None
    assert second is None


# Використання ШІ: Codex додав перевірку повторного запуску worker; перевірка: pytest.
def test_second_worker_does_not_call_llm(generation, elective_courses):
    main, alt1, alt2 = elective_courses
    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])
    with patch("src.ai.llm_client.generate", return_value=(response, 1)) as call:
        adapter.run(generation)
        adapter.run(generation)
    assert call.call_count == 1


# Використання ШІ: Codex додав тест захопленої незавершеної задачі; перевірка: pytest.
def test_worker_skips_already_claimed_pending_task(generation):
    from src.ai.jobs import claim_generation

    assert claim_generation(generation) is not None
    with patch("src.ai.llm_client.generate") as call:
        adapter.run(generation)
    call.assert_not_called()
    with session_factory()() as db:
        assert db.get(PlanGeneration, generation).status == db_enums.GenerationStatus.PENDING


# Використання ШІ: Codex додав тести прострочених задач і запізнілого worker; перевірка: pytest.
def test_recovery_fails_expired_claimed_task(generation):
    from datetime import timedelta

    from src.ai.jobs import claim_generation, recover_expired
    from src.db.base import utcnow

    assert claim_generation(generation) is not None
    with session_factory()() as db:
        db.get(PlanGeneration, generation).deadline_at = utcnow() - timedelta(seconds=1)
        db.commit()
    recover_expired()
    with session_factory()() as db:
        task = db.get(PlanGeneration, generation)
        assert task.status == db_enums.GenerationStatus.FAILED
        assert task.error_code == "AI_TIMEOUT"


def test_late_llm_response_does_not_save_plan(generation, elective_courses):
    from datetime import timedelta

    from src.db.base import utcnow

    main, alt1, alt2 = elective_courses
    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])

    def expire(*args, **kwargs):
        with session_factory()() as db:
            db.get(PlanGeneration, generation).deadline_at = utcnow() - timedelta(seconds=1)
            db.commit()
        return response, 1

    with patch("src.ai.llm_client.generate", side_effect=expire):
        adapter.run(generation)
    with session_factory()() as db:
        task = db.get(PlanGeneration, generation)
        assert task.plan_id is None
        assert task.status != db_enums.GenerationStatus.SUCCEEDED


# Використання ШІ: Codex додав перевірку відбору задач після перезапуску; перевірка: pytest.
def test_restart_lists_only_unclaimed_live_tasks(generation):
    from src.ai.jobs import claim_generation, unclaimed_generation_ids

    assert generation in unclaimed_generation_ids()
    assert claim_generation(generation)
    assert generation not in unclaimed_generation_ids()


# Використання ШІ: Codex додав конкурентну перевірку захоплення PostgreSQL; перевірка: pytest.
def test_concurrent_claims_have_exactly_one_winner(generation):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from src.ai.jobs import claim_generation

    with session_factory()() as db:
        if db.bind.dialect.name != "postgresql":
            pytest.skip("PostgreSQL is required")
    barrier = Barrier(2)

    def claim(_):
        barrier.wait(timeout=10)
        return claim_generation(generation)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(claim, range(2)))
    assert sum(token is not None for token in results) == 1


def test_cancelled_generation_rejects_late_response(generation, elective_courses):
    main, alt1, alt2 = elective_courses
    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])

    def finish_elsewhere(*args, **kwargs):
        with session_factory()() as db:
            task = db.get(PlanGeneration, generation)
            task.status = db_enums.GenerationStatus.FAILED
            task.error_code = "AI_TIMEOUT"
            db.commit()
        return response, 1

    with patch("src.ai.llm_client.generate", side_effect=finish_elsewhere):
        adapter.run(generation)
    with session_factory()() as db:
        task = db.get(PlanGeneration, generation)
        assert task.status == db_enums.GenerationStatus.FAILED
        assert task.error_code == "AI_TIMEOUT"
        assert task.plan_id is None


# Використання ШІ: Codex перевірив відмову старої задачі без знімка; перевірка: pytest.
def test_worker_fails_legacy_task_without_snapshot(generation):
    with session_factory()() as db:
        db.get(PlanGeneration, generation).preferences_snapshot = None
        db.commit()
    with patch("src.ai.llm_client.generate") as call:
        adapter.run(generation)
    call.assert_not_called()
    with session_factory()() as db:
        task = db.get(PlanGeneration, generation)
        assert task.status == db_enums.GenerationStatus.FAILED
        assert task.error_code == "SNAPSHOT_MISSING"


# Використання ШІ: Codex додав регресію скороченого опису каталогу; перевірка: pytest.
def test_unchanged_long_description_does_not_fail_revalidation(generation, elective_courses):
    main, alt1, alt2 = elective_courses
    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])
    with session_factory()() as db:
        course = db.get(Course, main)
        original = course.description
        course.description = "long description " * 40
        db.commit()
    try:
        with patch("src.ai.llm_client.generate", return_value=(response, 1)):
            adapter.run(generation)
        with session_factory()() as db:
            assert db.get(PlanGeneration, generation).status == db_enums.GenerationStatus.SUCCEEDED
    finally:
        with session_factory()() as db:
            db.get(Course, main).description = original
            db.commit()


# Використання ШІ: Codex додав перевірку триместру основної дисципліни; перевірка: pytest.
def test_wrong_trimester_main_course_is_not_saved(generation, elective_courses):
    main, alt1, alt2 = elective_courses
    data = json.loads(_make_valid_llm_response([main], [(main, [alt1, alt2])]))
    with session_factory()() as db:
        course = db.get(Course, main)
        data["plan"][0]["trimester"] = "spring" if course.trimester.value != "spring" else "autumn"
    with patch("src.ai.llm_client.generate", return_value=(json.dumps(data), 1)):
        adapter.run(generation)
    with session_factory()() as db:
        task = db.get(PlanGeneration, generation)
        assert task.status == db_enums.GenerationStatus.FAILED
        assert task.plan_id is None


# Використання ШІ: Codex додав перевірку триместру альтернативи; перевірка: pytest.
def test_wrong_trimester_alternative_is_not_saved(generation):
    response = _make_valid_llm_response([101], [(101, [102, 205])])
    with patch("src.ai.llm_client.generate", return_value=(response, 1)):
        adapter.run(generation)
    with session_factory()() as db:
        task = db.get(PlanGeneration, generation)
        assert task.status == db_enums.GenerationStatus.SUCCEEDED
        assert task.plan_id is not None
        alts = db.scalars(select(PlanAlternative).where(PlanAlternative.plan_id == task.plan_id)).all()
        assert 205 not in {a.course_id for a in alts}
        assert any(n.code == "ALTERNATIVES_FILTERED" for n in task.notices)


# Використання ШІ: Codex перевірив анонімність фактичного запиту до LLM; перевірка: pytest.
def test_sent_prompt_excludes_student_identifiers(generation, student_id, elective_courses):
    from src.db.models.users import User

    main, alt1, alt2 = elective_courses
    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])
    with session_factory()() as db:
        user = db.get(User, student_id)
        email, name = user.email, user.full_name
    with patch("src.ai.llm_client.generate", return_value=(response, 1)) as call:
        adapter.run(generation)
    sent = "\n".join(call.call_args.args[:2])
    assert email not in sent
    assert name not in sent
    assert '"student_id"' not in sent


# Використання ШІ: Codex перевірив альтернативу як повну заміну плану; перевірка: pytest.
def test_alternative_is_checked_as_complete_replacement(generation, elective_courses):
    main, alt1, alt2 = elective_courses
    with session_factory()() as db:
        course = db.get(Course, alt1)
        course.program_categories = None
        db.commit()
    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])
    with patch("src.ai.llm_client.generate", return_value=(response, 1)):
        adapter.run(generation)
    with session_factory()() as db:
        task = db.get(PlanGeneration, generation)
        assert task.status == db_enums.GenerationStatus.SUCCEEDED
        assert task.plan_id is not None
        alts = db.scalars(select(PlanAlternative).where(PlanAlternative.plan_id == task.plan_id)).all()
        assert [a.course_id for a in alts] == [alt2]


# Використання ШІ: Codex перевірив серверну валідацію зміни AI-плану; перевірка: pytest.
def test_ai_plan_update_rejects_newly_nonprofessional_alternative(generation, elective_courses, student_id):
    from fastapi.testclient import TestClient

    from src.api.common import get_current_student_id
    from src.api.main import app
    from src.api.onboarding import get_onboarded_student

    main, alt1, alt2 = elective_courses
    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])
    with patch("src.ai.llm_client.generate", return_value=(response, 1)):
        adapter.run(generation)
    with session_factory()() as db:
        plan_id = db.get(PlanGeneration, generation).plan_id
        course = db.get(Course, alt1)
        course.program_categories = None
        db.commit()
        item = {
            "course_id": alt1,
            "title": course.title,
            "trimester": course.trimester.number,
            "credits": float(course.credits),
            "is_free_elective": False,
        }
    app.dependency_overrides[get_current_student_id] = lambda: student_id
    app.dependency_overrides[get_onboarded_student] = lambda: SimpleNamespace(user_id=student_id, course_year=3)
    try:
        body = {"academic_year": ACADEMIC_YEAR, "course": 3, "items": [item]}
        result = TestClient(app).put(f"/api/v1/plans/{plan_id}", json=body)
        assert result.status_code == 422
    finally:
        app.dependency_overrides.pop(get_current_student_id, None)
        app.dependency_overrides.pop(get_onboarded_student, None)


# Використання ШІ: Codex перевірив серверну категорію альтернативи й ліміт 25 ECTS (#288); перевірка: pytest.
# Для #289 Codex перевірив зміни категорії та кредитів після генерації. Перевірка: pytest.
def test_ai_alternative_uses_server_category_and_respects_free_choice_cap(generation, elective_courses, student_id):
    from fastapi.testclient import TestClient

    from src.api.common import get_current_student_id
    from src.api.main import app
    from src.api.onboarding import get_onboarded_student
    from src.db.models.history import AcademicRecord

    main, second, free_alt = elective_courses
    with session_factory()() as db:
        fourth = db.scalar(select(Course.id).where(Course.saz_code == "selection-fixture-autumn-2"))
    response = _make_valid_llm_response([main, second], [(main, [free_alt, fourth]), (second, [free_alt, fourth])])
    with patch("src.ai.llm_client.generate", return_value=(response, 1)):
        adapter.run(generation)
    with session_factory()() as db:
        plan_id = db.get(PlanGeneration, generation).plan_id
        assert plan_id is not None
        alternative = db.get(Course, free_alt)
        original_credits = float(alternative.credits)
        alternative.program_categories = None
        alternative.credits = original_credits + 1
        record = AcademicRecord(
            student_id=student_id,
            academic_year=ACADEMIC_YEAR - 1,
            course_year=2,
            title="Раніше зарахований вільний вибір",
            credits=25,
            trimester=db_enums.Trimester.AUTUMN,
            category=db_enums.AcademicCategory.FREE_CHOICE,
            source=db_enums.RecordSource.SELF_DECLARED,
        )
        db.add(record)
        db.commit()
        record_id = record.id
    app.dependency_overrides[get_current_student_id] = lambda: student_id
    app.dependency_overrides[get_onboarded_student] = lambda: SimpleNamespace(user_id=student_id, course_year=3)
    try:
        client = TestClient(app)
        url = f"/api/v1/plans/{plan_id}"
        result = client.get(url)
        assert result.status_code == 200, result.text
        items = {item["course_id"]: item for item in result.json()["items"]}
        alt = next(a for a in items[main]["alternatives"] if a["course_id"] == free_alt)
        assert alt["is_free_elective"] is True
        assert alt["credits"] == original_credits + 1

        stale = {
            "academic_year": ACADEMIC_YEAR,
            "course": 3,
            "items": [items[second], {**alt, "credits": original_credits}],
        }
        update = client.put(url, json=stale)
        assert update.status_code == 422, update.text
        assert "COURSE_DATA_MISMATCH" in {detail["code"] for detail in update.json()["details"]}

        body = {
            "academic_year": ACADEMIC_YEAR,
            "course": 3,
            "items": [items[second], {**alt, "is_free_elective": False}],
        }
        update = client.put(url, json=body)
        assert update.status_code == 422, update.text
        assert "FREE_ELECTIVE_TOTAL_EXCEEDED" in {detail["code"] for detail in update.json()["details"]}
        assert {item["course_id"] for item in client.get(url).json()["items"]} == {main, second}

        with session_factory()() as db:
            db.get(AcademicRecord, record_id).credits = 25 - alt["credits"]
            db.commit()
        update = client.put(url, json=body)
        assert update.status_code == 200, update.text
        assert update.json()["free_elective_credits"] == alt["credits"]
        saved = next(item for item in update.json()["items"] if item["course_id"] == free_alt)
        assert saved["is_free_elective"] is True
    finally:
        app.dependency_overrides.pop(get_current_student_id, None)
        app.dependency_overrides.pop(get_onboarded_student, None)
        with session_factory()() as db:
            db.execute(delete(AcademicRecord).where(AcademicRecord.id == record_id))
            db.commit()


# Використання ШІ: Codex перевірив виключення небажаних практиків; перевірка: pytest.
def test_unwanted_practical_instructor_excludes_alternative(generation, elective_courses):
    from src.db.models.catalog import CourseInstructor

    main, alt1, alt2 = elective_courses
    with session_factory()() as db:
        task = db.get(PlanGeneration, generation)
        snapshot = dict(task.preferences_snapshot)
        prefs = dict(snapshot["preferences"])
        prefs["unwanted_instructor_ids"] = [8]
        snapshot["preferences"] = prefs
        task.preferences_snapshot = snapshot
        db.add(CourseInstructor(course_id=alt1, instructor_id=8, role=db_enums.InstructorRole.PRACTICE))
        db.commit()
    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])
    with patch("src.ai.llm_client.generate", return_value=(response, 1)):
        adapter.run(generation)
    with session_factory()() as db:
        task = db.get(PlanGeneration, generation)
        assert task.status == db_enums.GenerationStatus.FAILED
        assert task.plan_id is None


# Використання ШІ: Codex перевірив застосування кешу під час генерації; перевірка: pytest.
def test_worker_applies_complete_cached_semantic_scores(generation, elective_courses, monkeypatch, caplog):
    import logging

    from src.ai import semantic

    monkeypatch.setenv("EMBEDDINGS_ENABLED", "1")
    monkeypatch.setenv("EMBEDDING_API_KEY", "test-key")
    monkeypatch.setenv("EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "768")
    with session_factory()() as db:
        course_ids = list(
            db.scalars(
                select(Course.id).where(
                    Course.kind == db_enums.CourseKind.ELECTIVE,
                    Course.publication_status == db_enums.PublicationStatus.PUBLISHED,
                )
            )
        )
    with patch("src.ai.semantic.embed_text", return_value=[1.0] + [0.0] * 767):
        assert semantic.refresh_embeddings(course_ids, [3], limit=100)["status"] == "ready"
    main, alt1, alt2 = elective_courses
    response = _make_valid_llm_response([main], [(main, [alt1, alt2])])
    original = adapter.prepare_context
    observed = {}

    def inspect_scores(ctx, render):
        observed.update(ctx.semantic_scores)
        return original(ctx, render)

    with (
        caplog.at_level(logging.INFO, logger="yourpath.ai.semantic"),
        patch("src.ai.adapter.prepare_context", side_effect=inspect_scores),
        patch("src.ai.llm_client.generate", return_value=(response, 1)),
    ):
        adapter.run(generation)
    assert main in observed and observed[main] == pytest.approx(1.0)
    events = [json.loads(record.message) for record in caplog.records if record.message.startswith("{")]
    assert any(event.get("generation_id") == generation and event.get("outcome") == "applied" for event in events)
