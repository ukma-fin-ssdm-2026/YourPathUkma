"""SEC-001 acceptance cases. Run explicitly with tests/conftest.py loaded.

Використання ШІ: Codex додав перевірки журналу для читання власного плану
та відхиленого редагування чужого плану.
"""

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from src.api.main import app
from src.db.enums import AuditOutcome
from src.db.models.admin import AuditLog
from src.db.session import session_factory

client = TestClient(app)
AUTH = {"Authorization": "Bearer test"}


def test_owner_reads_saved_plan_without_audit_entry():
    with session_factory()() as db:
        count = select(func.count()).select_from(AuditLog).where(AuditLog.object_type == "IndividualPlan")
        before = db.scalar(count)
    response = client.get("/api/v1/plans/2", headers=AUTH)
    assert response.status_code == 200
    with session_factory()() as db:
        assert db.scalar(count) == before


def test_foreign_plan_update_is_denied_and_audited():
    headers = {**AUTH, "X-Request-ID": "sec001-update"}
    body = {"academic_year": 2026, "course": 2, "items": []}
    response = client.put("/api/v1/plans/3", headers=headers, json=body)
    assert response.status_code == 403
    assert response.json()["code"] == "PLAN_FORBIDDEN"
    with session_factory()() as db:
        entry = db.scalars(select(AuditLog).where(AuditLog.request_id == "sec001-update")).one()
        assert (entry.action, entry.outcome, entry.actor_id, entry.object_id) == (
            "plan.update",
            AuditOutcome.DENIED,
            42,
            3,
        )
