# Використання ШІ: Codex додав безпечний прапорець AI; перевірка: pytest.
"""
Використання ШІ: Codex виправив джерело client_id; перевірка: pytest і Ruff.

Ресурс «Система» (System): публічна конфігурація для фронтенду (GET /api/v1/config).

Використання ШІ: прапорці парсингу і віддаленого входу САЗ додано Codex. Перевірка: pytest.
Використання ШІ: увімкнено прапорець plan_export за допомогою Antigravity
(Gemini 2.5 Pro, Google DeepMind). Перевірка: pytest, ruff.

Без автентифікації. Ліміти тут мають збігатися з контрактом (docs/api/contract.md, §2.2 і §3.0),
щоб фронтенд брав їх звідси, а не дублював у власному коді.
"""

import os
from typing import Dict, Optional

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field, HttpUrl, TypeAdapter, ValidationError

from ...ai.config import generation_available
from ...ai.semantic import direction_suggestions_enabled
from ...parser.config import autorun_enabled, remote_login_enabled
from ..common import ApiError
from ..tokens import get_auth_settings

router = APIRouter(prefix="/api/v1", tags=["System"])

API_VERSION = "1.0.0"
_HTTP_URL = TypeAdapter(HttpUrl)


def _reviews_url() -> Optional[str]:
    value = os.getenv("REVIEWS_URL", "").strip()
    if not value.lower().startswith("https://") or any(character.isspace() for character in value):
        return None
    try:
        url = _HTTP_URL.validate_python(value)
    except ValidationError:
        return None
    if (url.host or "").rstrip(".") == "example.ukma.edu.ua" or url.username is not None or url.password is not None:
        return None
    return str(url)


class Limits(BaseModel):
    total_credits: int = Field(240, description="Кредитів за всю програму (4 роки)")
    free_choice_credits: int = Field(25, description="Ліміт вільного вибору за всі роки")
    professional_credits: int = Field(54, description="Орієнтир профорієнтовних кредитів")
    min_year_credits: int = Field(57, description="Мінімум кредитів на рік")
    max_directions: int = Field(3, description="Максимум напрямків розвитку")
    max_plan_items: int = Field(30, description="Максимум дисциплін у плані")
    max_item_credits: int = Field(30, description="Максимум кредитів однієї дисципліни")
    academic_year_min: int = Field(2024, description="Мінімальний навчальний рік")
    academic_year_max: int = Field(2030, description="Максимальний навчальний рік")
    max_upload_bytes: int = Field(10 * 1024 * 1024, description="Максимальний розмір документа деканату")


class LoadLevelHours(BaseModel):
    min_hours_per_week: Optional[int] = Field(None, description="Нижня межа годин на тиждень")
    max_hours_per_week: int = Field(..., description="Верхня межа годин на тиждень")


def certificate_programs_enabled() -> bool:
    """Сертифікатні програми (#321) вмикаються змінною CERTIFICATE_PROGRAMS=1; за замовчуванням вимкнено."""
    return os.getenv("CERTIFICATE_PROGRAMS", "0") == "1"


class Features(BaseModel):
    direction_suggestions: bool = False
    ai_generation: bool = Field(False, description="AI-генерація плану (етап 2)")
    certificate_programs: bool = Field(False, description="Сертифікатні програми (етап 2)")
    saz_catalog_live: bool = Field(False, description="Серверний парсинг каталогу САЗ")
    saz_remote_login: bool = Field(False, description="Віддалений вхід адміністратора до САЗ")
    saz_sync: bool = Field(False, description="Синхронізація з САЗ (заблоковано, R14)")
    plan_export: bool = Field(True, description="Експорт плану в PDF (use-case 16)")


class ConfigResponse(BaseModel):
    api_version: str = Field(API_VERSION, description="Версія API")
    google_client_id: str = Field(..., description="Публічний client_id для входу через Microsoft")
    allowed_email_domain: str = Field("ukma.edu.ua", description="Дозволений домен пошти")
    reviews_url: Optional[str] = Field(..., description="HTTPS-посилання на відгуки або null")
    limits: Limits
    load_levels: Dict[str, LoadLevelHours] = Field(..., description="Межі годин на тиждень для рівнів навантаження")
    features: Features


@router.get(
    "/config",
    response_model=ConfigResponse,
    summary="Публічна конфігурація для фронтенду",
    description="Ліміти нормативів і прапорці функцій. Без автентифікації, відповідь можна кешувати.",
    responses={200: {"description": "Конфігурацію отримано"}},
)
async def get_config(response: Response):
    client_id = get_auth_settings().client_id
    if not client_id and os.getenv("APP_ENV", "development") == "production":
        raise ApiError(503, "AUTH_NOT_CONFIGURED", "Вхід через Microsoft не налаштовано")
    response.headers["Cache-Control"] = "max-age=300"
    return ConfigResponse(
        google_client_id=client_id,
        reviews_url=_reviews_url(),
        limits=Limits(),
        load_levels={
            "low": LoadLevelHours(max_hours_per_week=20),
            "medium": LoadLevelHours(min_hours_per_week=20, max_hours_per_week=23),
            "high": LoadLevelHours(min_hours_per_week=23, max_hours_per_week=25),
        },
        features=Features(
            ai_generation=generation_available(),
            direction_suggestions=direction_suggestions_enabled(),
            certificate_programs=certificate_programs_enabled(),
            saz_catalog_live=autorun_enabled(),
            saz_remote_login=remote_login_enabled(),
        ),
    )
