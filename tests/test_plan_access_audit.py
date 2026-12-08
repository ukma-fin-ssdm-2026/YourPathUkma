"""
SEC-001 (#322): відхилена спроба доступу до чужого плану пишеться в audit_log; доступ власника й 404 — ні.

Використання ШІ: файл створено за допомогою Claude Code (Anthropic). Перевірка: pytest, ruff.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from src.api.main import app
from src.db import enums
from src.db.models.admin import AuditLog
from src.db.session import session_factory

client = TestClient(app)
AUTH = {"Authorization": "Bearer test"}
FOREIGN_PLAN_ID = 3  # план іншого студента із seed; студент 42 не є власником


def _entries(plan_id=None):
    with session_factory()() as db:
        query = select(AuditLog).where(AuditLog.object_type == "IndividualPlan")
        if plan_id is not None:
            query = query.where(AuditLog.object_id == plan_id)
        return list(db.scalars(query.order_by(AuditLog.id)))


@pytest.mark.parametrize(
    "method,path,action",
    [
        ("get", f"/api/v1/plans/{FOREIGN_PLAN_ID}", "plan.read"),
        ("delete", f"/api/v1/plans/{FOREIGN_PLAN_ID}", "plan.delete"),
        ("post", f"/api/v1/plans/{FOREIGN_PLAN_ID}/submit", "plan.submit"),
        # Використання ШІ: Codex перевірив аудит відмови для #356. Перевірка: pytest.
        ("post", f"/api/v1/plans/{FOREIGN_PLAN_ID}/withdraw", "plan.withdraw"),
        ("get", f"/api/v1/plans/{FOREIGN_PLAN_ID}/export", "plan.export"),
    ],
)
def test_foreign_plan_access_is_audited_as_denied(method, path, action):
    before = len(_entries(FOREIGN_PLAN_ID))
    response = getattr(client, method)(path, headers={**AUTH, "X-Request-ID": "req-audit-322"})
    assert response.status_code == 403
    assert response.json()["code"] == "PLAN_FORBIDDEN"

    new = _entries(FOREIGN_PLAN_ID)[before:]
    assert len(new) == 1
    assert new[0].action == action
    assert new[0].outcome == enums.AuditOutcome.DENIED
    assert new[0].actor_id == 42
    assert new[0].request_id == "req-audit-322"


def test_missing_plan_is_not_audited():
    before = len(_entries())
    response = client.get("/api/v1/plans/999999", headers=AUTH)
    assert response.status_code == 404
    assert len(_entries()) == before
