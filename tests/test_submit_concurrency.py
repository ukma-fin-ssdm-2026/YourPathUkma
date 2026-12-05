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
