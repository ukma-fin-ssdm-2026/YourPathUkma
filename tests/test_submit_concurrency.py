"""
Паралельне подання двох планів одного студента не може обійти ліміт вільного вибору.

Подання серіалізується блокуванням рядка студента (`_lock_student`). Тест потребує справжніх блокувань
рядків, тому виконується лише на PostgreSQL (у CI) і пропускається на SQLite.

Використання ШІ: файл створено за допомогою Claude (Claude Code). Перевірка: запуск на PostgreSQL 16
(з блокуванням проходить, без нього обидва плани стають submitted і тест падає).
Codex узгодив курс і кредити тестових планів із профілем та каталогом та додав паралельне подання
за той самий навчальний рік. Перевірка: pytest на PostgreSQL.
"""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from src.api.main import app
from src.api.plan_checks import free_elective_used_in_other_plans
from src.api.routes import plans as plans_routes
from src.db import enums as db_enums
from src.db.config import database_url
from src.db.models import Course, IndividualPlan, PlanItem
from src.db.session import session_factory

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not database_url().startswith("postgresql"),
        reason="Потрібні справжні блокування рядків PostgreSQL (на SQLite FOR UPDATE ігнорується)",
    ),
]

STUDENT = 42
YEAR = 2027
PROFESSIONAL_A, PROFESSIONAL_B, FREE_COURSE = 101, 102, 205  # seed: 205 без напрямків, 3 кредити


def _create_plan(professional_id: int, academic_year: int) -> int:
    with session_factory()() as db:
        professional = db.get(Course, professional_id)
        free = db.get(Course, FREE_COURSE)
        plan = IndividualPlan(
            student_id=STUDENT,
            academic_year=academic_year,
            course_year=2,
            status=db_enums.PlanStatus.DRAFT,
            total_credits=professional.credits + free.credits,
        )
        plan.items = [
            PlanItem(
                course_id=professional_id,
                trimester=professional.trimester,
                category=db_enums.PlanItemCategory.PROFESSIONAL,
            ),
            PlanItem(
                course_id=FREE_COURSE,
                trimester=free.trimester,
                category=db_enums.PlanItemCategory.FREE_CHOICE,
            ),
        ]
        db.add(plan)
        db.commit()
        return plan.id


@pytest.fixture
def two_draft_plans(second_year):
    first, second = _create_plan(PROFESSIONAL_A, YEAR), _create_plan(PROFESSIONAL_B, second_year)
    yield first, second
    with session_factory()() as db:
        db.execute(delete(IndividualPlan).where(IndividualPlan.id.in_([first, second])))
        db.commit()


@pytest.mark.parametrize(
    "second_year, rejected_status, rejected_code",
    [
        (YEAR, 409, "ACTIVE_PLAN_ALREADY_EXISTS"),
        (YEAR + 1, 422, "PLAN_VALIDATION_FAILED"),
    ],
    ids=["one-active-plan", "free-elective-limit"],
)
def test_parallel_submissions_preserve_plan_constraints(
    two_draft_plans, second_year, rejected_status, rejected_code, monkeypatch
):
    first, second = two_draft_plans
    if second_year != YEAR:
        with session_factory()() as db:
            baseline = free_elective_used_in_other_plans(db, STUDENT)
        # Кожен план окремо вміщується, а разом вони перевищили б ліміт.
        monkeypatch.setattr("src.services.plan_rules.FREE_ELECTIVE_LIMIT", baseline + 3.5)

    # Змушуємо обидва запити дійти до кінця перевірки «одночасно». З блокуванням другий запит чекає на замок і
    # до бар'єра не доходить, тому бар'єр спрацьовує по тайм-ауту.
    barrier = threading.Barrier(2)
    original_check = plans_routes.enforce_submit_rules

    def check_then_meet(*args, **kwargs):
        original_check(*args, **kwargs)
        try:
            barrier.wait(timeout=2)
        except threading.BrokenBarrierError:
            pass

    monkeypatch.setattr(plans_routes, "enforce_submit_rules", check_then_meet)

    results = {}

    def submit(plan_id: int) -> None:
        results[plan_id] = TestClient(app).post(f"/api/v1/plans/{plan_id}/submit")

    threads = [threading.Thread(target=submit, args=(plan_id,)) for plan_id in (first, second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(response.status_code for response in results.values()) == [200, rejected_status], results
    rejected = next(response for response in results.values() if response.status_code == rejected_status)
    assert rejected.json()["code"] == rejected_code
    if second_year != YEAR:
        assert "FREE_ELECTIVE_TOTAL_EXCEEDED" in rejected.text
    with session_factory()() as db:
        statuses = [db.scalar(select(IndividualPlan.status).where(IndividualPlan.id == pid)) for pid in (first, second)]
    assert sorted(status.value for status in statuses) == ["draft", "submitted"]

# Використання ШІ: Codex додав паралельне повернення плану та вибір двох чернеток (#356).
# Перевірка: pytest на PostgreSQL.
def test_parallel_withdraw_and_replacements_allow_only_one_active_plan(verified_deanery_document, monkeypatch):
    verified_deanery_document(YEAR)
    active, first, second = (_create_plan(course_id, YEAR) for course_id in (
        PROFESSIONAL_A, PROFESSIONAL_A, PROFESSIONAL_B,
    ))
    plan_ids = (active, first, second)

    def post(plan_id, action):
        return TestClient(app).post(f"/api/v1/plans/{plan_id}/{action}")

    try:
        initial = post(active, "submit")
        assert initial.status_code == 200, initial.text

        withdraw_locked = threading.Event()
        allow_withdraw = threading.Event()
        submit_started = threading.Barrier(3)
        find_plan = plans_routes._find_plan

        def hold_withdraw_lock(db, plan_id, student_id, request, *, for_update=False):
            plan = find_plan(db, plan_id, student_id, request, for_update=for_update)
            if request.url.path.endswith("/withdraw"):
                withdraw_locked.set()
                assert allow_withdraw.wait(timeout=10)
            return plan

        monkeypatch.setattr(plans_routes, "_find_plan", hold_withdraw_lock)

        def submit(plan_id):
            submit_started.wait(timeout=10)
            return post(plan_id, "submit")

        with ThreadPoolExecutor(max_workers=3) as executor:
            withdrawal = executor.submit(post, active, "withdraw")
            try:
                assert withdraw_locked.wait(timeout=10)
                submissions = [executor.submit(submit, plan_id) for plan_id in (first, second)]
                submit_started.wait(timeout=10)
            finally:
                allow_withdraw.set()
            withdrawn = withdrawal.result(timeout=15)
            responses = [future.result(timeout=15) for future in submissions]

        assert withdrawn.status_code == 200, withdrawn.text
        assert sorted(response.status_code for response in responses) == [200, 409]
        assert next(r for r in responses if r.status_code == 409).json()["code"] == "ACTIVE_PLAN_ALREADY_EXISTS"
        with session_factory()() as db:
            statuses = {plan.id: plan.status for plan in db.scalars(
                select(IndividualPlan).where(IndividualPlan.id.in_(plan_ids))
            )}
        assert statuses[active] == db_enums.PlanStatus.DRAFT
        assert list(statuses.values()).count(db_enums.PlanStatus.SUBMITTED) == 1
    finally:
        with session_factory()() as db:
            db.execute(delete(IndividualPlan).where(IndividualPlan.id.in_(plan_ids)))
            db.commit()
