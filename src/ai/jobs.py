"""Atomic generation job claims.

Використання ШІ: Codex реалізував атомарне захоплення; перевірка: pytest.
"""

from uuid import uuid4

from sqlalchemy import update

from ..db.base import utcnow
from ..db.enums import GenerationStatus
from ..db.models.ai import PlanGeneration
from ..db.session import session_factory


def claim_generation(generation_id: int) -> str | None:
    token = str(uuid4())
    now = utcnow()
    with session_factory()() as db:
        result = db.execute(
            update(PlanGeneration)
            .where(
                PlanGeneration.id == generation_id,
                PlanGeneration.status == GenerationStatus.PENDING,
                PlanGeneration.worker_token.is_(None),
                PlanGeneration.deadline_at > now,
            )
            .values(worker_token=token, claimed_at=now)
        )
        db.commit()
        return token if result.rowcount == 1 else None


def recover_expired() -> int:
    now = utcnow()
    with session_factory()() as db:
        result = db.execute(
            update(PlanGeneration)
            .where(
                PlanGeneration.status == GenerationStatus.PENDING,
                PlanGeneration.deadline_at <= now,
            )
            .values(
                status=GenerationStatus.FAILED,
                error_code="AI_TIMEOUT",
                error_message="Час генерації вичерпано. Повторіть запуск.",
                finished_at=now,
            )
        )
        db.commit()
        return result.rowcount


def unclaimed_generation_ids() -> list[int]:
    from sqlalchemy import select

    with session_factory()() as db:
        return list(
            db.scalars(
                select(PlanGeneration.id).where(
                    PlanGeneration.status == GenerationStatus.PENDING,
                    PlanGeneration.worker_token.is_(None),
                    PlanGeneration.deadline_at > utcnow(),
                )
            )
        )
