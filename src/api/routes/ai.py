# Використання ШІ: Codex додав безпечні коди помилок; перевірка: pytest.
# Використання ШІ: Codex обмежив запуск налаштованим AI; перевірка: pytest.
# Використання ШІ: Codex додав абсолютний дедлайн генерації; перевірка: pytest.
# Використання ШІ: Codex додав перевірку посилань побажань; перевірка: pytest.
"""
Ресурс «AI-генерація» (AI generation): створення плану за побажаннями (contract.md §3.7).

POST /plan-generations, GET /plan-generations/{generation_id}.

Генерація асинхронна (R10): запит повертає 202, фронтенд опитує статус. Ліміт: 1 активна генерація
на студента, 20 на добу (R10).

Використання ШІ: файл доповнено за допомогою Antigravity (Google DeepMind):
додано запуск BackgroundTask після POST /plan-generations (adapter.run via worker.run_generation_task),
імпорт BackgroundTasks, схему PlanGenerationRequest(PreferencesRequest), збереження preferences перед генерацією.
Antigravity (Gemini 4 Hydrogen) додав атомарне блокування FOR UPDATE та заголовок Retry-After для ліміту 20/добу (#298).
Codex додав ознаку ai_daily для розрізнення причин 429. Перевірка: HTTP-регресії на PostgreSQL.
Перевірено: pytest tests/test_ai.py tests/test_ai_worker.py tests/reliability, ruff check src/api/routes/ai.py.
"""

import os
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...ai.config import generation_available
from ...ai.worker import run_generation_task
from ...db import enums as db_enums
from ...db.base import utcnow
from ...db.models.ai import PlanGeneration
from ...db.models.users import StudentProfile
from ...db.session import get_db
from ...services.load_levels import AutoLoadError, calculate_auto_load_levels
from ..common import MAX_DATABASE_ID, ApiError, ErrorDetail, ErrorResponse, error_responses, get_current_student_id
from ..onboarding import get_onboarded_student
from ..plan_checks import document_requirement_violations
from .preferences import PreferencesRequest, validate_preference_references

router = APIRouter(prefix="/api/v1", tags=["AI generation"])

_GENERATION_NOT_FOUND = ("GENERATION_NOT_FOUND", "Генерації з ID 77 не знайдено")
_GENERATION_IN_PROGRESS = ("GENERATION_IN_PROGRESS", "Вже виконується генерація плану")
_RATE_LIMITED = ("RATE_LIMITED", "Досягнуто ліміт генерацій (20 за добу)")


def autorun_enabled() -> bool:
    """Чи запускати AI-генерацію у фоні автоматично (AI_AUTORUN=0 для тестів API)."""
    return os.getenv("AI_AUTORUN", "0") == "1"


class PlanGenerationRequest(PreferencesRequest):
    """Тіло POST /plan-generations: як побажання, але `academic_year` обов'язковий (contract.md §3.7)."""

    academic_year: int = Field(..., ge=2024, le=2030, examples=[2026], description="Навчальний рік")


class GenerationNotice(BaseModel):
    code: str = Field(..., examples=["UNWANTED_INSTRUCTOR_UNAVOIDABLE"])
    message: str = Field(..., examples=["Дисципліну X викладає лише обраний вами небажаний викладач"])
    course_id: Optional[int] = Field(None, examples=[140])


class PlanGenerationResponse(BaseModel):
    id: int = Field(..., examples=[77])
    status: db_enums.GenerationStatus = Field(..., examples=["pending"])
    plan_id: Optional[int] = Field(None, examples=[9])
    notices: List[GenerationNotice] = Field(default_factory=list)
    error: Optional[str] = Field(None, description="Безпечне повідомлення, якщо status=failed")
    error_code: Optional[str] = Field(None, description="Код помилки генерації")
    created_at: datetime = Field(..., examples=["2026-10-08T10:00:00Z"])
    finished_at: Optional[datetime] = Field(None, examples=["2026-10-08T10:01:12Z"])


@router.post(
    "/plan-generations",
    response_model=PlanGenerationResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Запустити AI-генерацію плану",
    description="Створює задачу зі статусом `pending`. Фронтенд опитує GET /plan-generations/{id}.",
    responses={
        202: {"description": "Генерацію запущено"},
        503: {"description": "AI не налаштовано або вимкнено", "model": ErrorResponse},
        **error_responses(
            401,
            409,
            422,
            429,
            overrides={
                409: _GENERATION_IN_PROGRESS,
                429: _RATE_LIMITED,
            },
        ),
    },
)
def start_generation(
    payload: PlanGenerationRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    profile: StudentProfile = Depends(get_onboarded_student),
    db: Session = Depends(get_db),
):
    # Атомарне блокування профілю студента для запобігання race conditions при одночасних запитах
    db.execute(select(StudentProfile.user_id).where(StudentProfile.user_id == profile.user_id).with_for_update())

    # Перевірка активних генерацій
    active = db.scalar(
        select(PlanGeneration.id).where(
            PlanGeneration.student_id == profile.user_id,
            PlanGeneration.status == db_enums.GenerationStatus.PENDING,
        )
    )
    if active:
        raise ApiError(409, *_GENERATION_IN_PROGRESS)

    # Перевірка ліміту 20/добу
    since = utcnow() - timedelta(hours=24)
    recent_generations = db.scalars(
        select(PlanGeneration)
        .where(
            PlanGeneration.student_id == profile.user_id,
            PlanGeneration.created_at >= since,
        )
        .order_by(PlanGeneration.created_at.asc())
    ).all()

    if len(recent_generations) >= 20:
        oldest_recent = recent_generations[0].created_at
        retry_seconds = max(1, int((oldest_recent + timedelta(hours=24) - utcnow()).total_seconds() + 0.999))
        raise ApiError(
            429,
            _RATE_LIMITED[0],
            _RATE_LIMITED[1],
            details=[ErrorDetail(field="rate_limit", message="ai_daily")],
            headers={"Retry-After": str(retry_seconds)},
        )

    if not generation_available():
        raise ApiError(503, "AI_DISABLED", "AI-генерація зараз недоступна")
    if profile.course_year == 1:
        raise ApiError(422, "CONSTRUCTOR_UNAVAILABLE", "Для першого курсу план формує деканат")
    missing_documents = document_requirement_violations(db, profile.user_id, payload.academic_year, profile.course_year)
    if missing_documents:
        raise ApiError(
            422,
            missing_documents[0].code,
            missing_documents[0].message,
            [ErrorDetail(field="deanery_document", code=v.code, message=v.message) for v in missing_documents],
        )
    validate_preference_references(payload, payload.academic_year, db)
    snapshot = payload.model_dump(mode="json")
    if profile.course_year == 4:
        try:
            auto = calculate_auto_load_levels(db, profile.user_id, payload.academic_year)
        except AutoLoadError as exc:
            raise ApiError(exc.status_code, exc.code, exc.message)
        snapshot["load_levels"] = {
            "autumn": auto.autumn_level,
            "spring": auto.spring_level,
            "summer": auto.summer_level,
        }

    # Створення задачі генерації
    created_at = utcnow()
    generation = PlanGeneration(
        created_at=created_at,
        deadline_at=created_at + timedelta(seconds=300),
        student_id=profile.user_id,
        academic_year=payload.academic_year,
        status=db_enums.GenerationStatus.PENDING,
        preferences_snapshot={"version": 1, "preferences": snapshot},
    )
    db.add(generation)
    db.commit()
    db.refresh(generation)

    # Запускаємо AI-воркер як BackgroundTask (генерація асинхронна, R10)
    if autorun_enabled():
        background_tasks.add_task(run_generation_task, generation.id)

    response.headers["Location"] = f"/api/v1/plan-generations/{generation.id}"
    return PlanGenerationResponse(
        id=generation.id,
        status=generation.status,
        plan_id=generation.plan_id,
        notices=[],
        created_at=generation.created_at,
    )


@router.get(
    "/plan-generations/{generation_id}",
    response_model=PlanGenerationResponse,
    summary="Статус AI-генерації",
    # Використання ШІ: Codex уточнив контракт видимості пропозиції (#293). Перевірка — OpenAPI і pytest.
    description="Фронтенд опитує, доки статус `pending`. При `succeeded` є `plan_id` незбереженої AI-пропозиції.",
    responses={
        200: {"description": "Статус отримано"},
        **error_responses(401, 404, 422, overrides={404: _GENERATION_NOT_FOUND}),
    },
)
def get_generation_status(
    generation_id: int = Path(..., gt=0, le=MAX_DATABASE_ID, examples=[77]),
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    generation = db.get(PlanGeneration, generation_id)
    if not generation or generation.student_id != student_id:
        raise ApiError(404, *_GENERATION_NOT_FOUND)

    notices = [GenerationNotice(code=n.code, message=n.message, course_id=n.course_id) for n in generation.notices]
    return PlanGenerationResponse(
        id=generation.id,
        status=generation.status,
        plan_id=generation.plan_id,
        notices=notices,
        error=(
            {
                "AI_TIMEOUT": "Час генерації вичерпано. Повторіть запуск.",
                "AI_UNAVAILABLE": "AI-сервіс недоступний. Спробуйте пізніше.",
                "INSUFFICIENT_COURSE_CANDIDATES": "Недостатньо дисциплін для плану та альтернатив.",
                "AI_CONTEXT_TOO_LARGE": "Дані для генерації перевищують допустимий розмір.",
                "SNAPSHOT_MISSING": "Побажання не збережено. Повторіть запуск генерації.",
            }.get(generation.error_code, "Не вдалося згенерувати план. Спробуйте ще раз.")
            if generation.status == db_enums.GenerationStatus.FAILED
            else None
        ),
        error_code=generation.error_code,
        created_at=generation.created_at,
        finished_at=generation.finished_at,
    )
