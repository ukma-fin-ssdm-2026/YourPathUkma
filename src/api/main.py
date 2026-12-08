# Використання ШІ: Codex захистив фонові задачі та завершення; перевірка: pytest, SonarCloud.
# Використання ШІ: Codex додав відновлення генерацій при запуску; перевірка: pytest.
"""
Використання ШІ: Codex підключив health.router та спільну перевірку готовності для /health;
Antigravity (Gemini 4 Hydrogen) додав RateLimitMiddleware та заголовок Retry-After до CORS (#298).
перевірка: pytest, Ruff і перегенерація OpenAPI.

Точка входу API YourPathUkma. Запуск з кореня репозиторію:

    uvicorn src.api.main:app --reload --port 3000

OpenAPI-специфікація генерується з коду при старті сервера (lifespan) і зберігається
у docs/api/openapi-generated.yaml та docs/api/openapi-generated.json. Вручну її не редагувати.

Використання ШІ: файл створено за допомогою Claude (Anthropic) на основі шаблону викладача (ЛР4).
Перевірка: запуск сервера, перевірка появі/оновлення openapi-generated.yaml після зміни коду,
перегляд Swagger UI (/api-docs) і ReDoc (/redoc).

Правки за зовнішнім рев'ю (review/received/review-report.md) внесено за допомогою Claude (Claude Code):
імпорти нагорі, журналювання замість print, X-Request-ID, CORS з env, захист від MCP_DEV_MODE у продакшні.
Перевірено: pytest і ruff check src/api.

Додатково (Claude, Anthropic): додано відсутні імпорти роутерів preferences, user, deanery (без них застосунок
не стартував з NameError) і виклик init_database() при старті (міграції та демо-дані).
Перевірка: ручний огляд; запуск сервера, pytest і ruff check src/api виконати перед комітом.

Правка за зауваженням №1 рев'ю (Claude, Anthropic): CORSMiddleware тепер додається останнім (найзовнішній
middleware), щоб CORS-заголовки були й на відповідях з помилками. Перевірка: pytest, ruff check src/api та
ручний запит з заголовком Origin до маршруту, що повертає помилку, виконати перед комітом.

Використання ШІ: маршрути віддаленого входу САЗ підключено Codex. Перевірка: pytest.

Опис API про автентифікацію оновлено за допомогою Claude (Claude Code): прибрано застарілу згадку про заглушку
з будь-яким непорожнім токеном. Перевірка: перегенерація docs/api/openapi-generated.* і pytest.
"""

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import yaml
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi

from ..ai.jobs import recover_expired, unclaimed_generation_ids
from ..ai.worker import run_generation_task
from ..db.migrate import init_database
from ..parser.remote_login import remote_login
from . import health
from .common import RequestIdMiddleware, assert_safe_environment, cors_origins, register_error_handlers
from .frontend_site import mount_frontend
from .rate_limiter import RateLimitMiddleware
from .routes import ai, auth, certificates, deanery, disciplines, plans, preferences, reference, system, user
from .routes.admin import audit as admin_audit
from .routes.admin import catalog as admin_catalog
from .routes.admin import certificates as admin_certificates
from .routes.admin import saz_session as admin_saz_session
from .routes.admin import sync as admin_sync
from .routes.admin import users as admin_users

# Змінні з .env (MS_*, JWT_SECRET, DATABASE_URL…). Задані в оболонці й у CI змінні не перезаписуються.
# Модулі читають оточення під час виклику, а не під час імпорту, тож завантаження тут достатнє.
if os.getenv("SKIP_DOTENV") != "1":  # тести задають SKIP_DOTENV=1, щоб локальний .env не впливав на них
    load_dotenv()

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("yourpath.api")

DOCS_DIR = Path(__file__).resolve().parents[2] / "docs" / "api"


def save_openapi_spec(app: FastAPI) -> None:
    """Зберігає автоматично згенеровану специфікацію OpenAPI у файли."""
    spec = app.openapi()
    try:
        DOCS_DIR.mkdir(parents=True, exist_ok=True)
        (DOCS_DIR / "openapi-generated.yaml").write_text(
            yaml.safe_dump(spec, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )
        (DOCS_DIR / "openapi-generated.json").write_text(
            json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except OSError:
        logger.warning("Не вдалося зберегти OpenAPI-специфікацію в %s", DOCS_DIR, exc_info=True)
        return
    logger.info("OpenAPI-специфікацію згенеровано з коду: %s", DOCS_DIR / "openapi-generated.yaml")


async def _generation_recovery_loop() -> None:
    active: set[int] = set()
    tasks: set[asyncio.Task] = set()

    async def run_task(generation_id: int) -> None:
        try:
            await asyncio.to_thread(run_generation_task, generation_id)
        finally:
            active.discard(generation_id)

    try:
        while True:
            try:
                await asyncio.to_thread(recover_expired)
                if ai.autorun_enabled():
                    ids = await asyncio.to_thread(unclaimed_generation_ids)
                    for generation_id in ids:
                        if generation_id not in active:
                            active.add(generation_id)
                            task = asyncio.create_task(run_task(generation_id))
                            tasks.add(task)
                            task.add_done_callback(tasks.discard)
            except Exception:
                logger.error("AI generation recovery failed")
            await asyncio.sleep(15)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _deanery_expiry_loop():
    while True:
        try:
            await asyncio.to_thread(deanery.expire_pending_documents)
        except Exception:
            logger.exception("Не вдалося завершити прострочені спроби розпізнавання")
        await asyncio.sleep(30)


@asynccontextmanager
async def lifespan(app: FastAPI):
    assert_safe_environment()
    init_database()
    save_openapi_spec(app)
    recovery = asyncio.create_task(_generation_recovery_loop())
    deanery_expiry = asyncio.create_task(_deanery_expiry_loop())
    logger.info("Swagger UI: http://127.0.0.1:3000/api-docs, ReDoc: http://127.0.0.1:3000/redoc")
    try:
        yield
    finally:
        deanery_expiry.cancel()
        with suppress(asyncio.CancelledError):
            await deanery_expiry
        recovery.cancel()
        with suppress(asyncio.CancelledError):
            await recovery
        await remote_login.shutdown()


app = FastAPI(
    title="YourPathUkma API",
    description=(
        "REST API платформи для побудови індивідуального навчального плану студентів НаУКМА: "
        "плани вибіркових дисциплін, каталог дисциплін, контроль кредитного навантаження.\n\n"
        "**Автентифікація:** JWT Bearer (Microsoft 365 SSO). Access-токен видає `POST /auth/microsoft`; "
        "у Swagger UI натисніть Authorize і вставте токен (для розробки: `python -m scripts.issue_token <email>`)."
    ),
    version="1.0.0",
    docs_url="/api-docs",
    redoc_url="/redoc",
    servers=[
        {
            "url": "http://localhost:3000",
            "description": "Local development server (localhost)",
        }
    ],
    openapi_tags=[
        {"name": "System", "description": "Системні маршрути (моніторинг)"},
        {"name": "Plans", "description": "Індивідуальні навчальні плани студента (CRUD)"},
        {"name": "Disciplines", "description": "Каталог дисциплін (читання, фільтри)"},
        {"name": "Auth", "description": "Вхід через Microsoft, оновлення і відкликання токена"},
        {"name": "Reference", "description": "Довідники: напрямки розвитку і викладачі"},
        {"name": "Preferences", "description": "Побажання студента на навчальний рік"},
        {"name": "Deanery documents", "description": "Документи деканату"},
        {"name": "Admin", "description": "Адміністрування: користувачі, довідники, синхронізація, аудит"},
        {"name": "User", "description": "Профіль студента, онбординг, академічна історія"},
        {"name": "AI generation", "description": "Асинхронна AI-генерація плану за побажаннями"},
        {"name": "Certificates", "description": "Сертифікатні програми факультету"},
    ],
    lifespan=lifespan,
)


# Порядок важливий: у Starlette останній доданий middleware виконується першим (найзовнішній).
# CORSMiddleware має бути доданий останнім, щоб CORS-заголовки були і на відповідях з помилками.
app.add_middleware(RateLimitMiddleware)
app.add_middleware(RequestIdMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "X-SAZ-Login-Host", "Retry-After"],
)

register_error_handlers(app)
app.include_router(health.router)
app.include_router(plans.router)
app.include_router(disciplines.router)
app.include_router(auth.router)
app.include_router(reference.router)
app.include_router(system.router)
app.include_router(preferences.router)
app.include_router(user.router)
app.include_router(deanery.router)
app.include_router(admin_users.router)
app.include_router(admin_catalog.router)
app.include_router(admin_sync.router)
app.include_router(admin_saz_session.router)
app.include_router(admin_audit.router)
app.include_router(ai.router)
app.include_router(certificates.router)
app.include_router(admin_certificates.router)


@app.get(
    "/health",
    responses={503: {"description": "Критична залежність недоступна"}},
    tags=["System"],
    summary="Перевірка стану системи (Healthcheck)",
)
def health_check():
    """Перевіряє готовність БД і Microsoft, як і /health/ready."""
    return health.readiness_check()


# Використання ШІ: Codex описав загальні 429 для API. Перевірка: OpenAPI-регресія та генерація.
def rate_limited_openapi():
    if app.openapi_schema is None:
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
            tags=app.openapi_tags,
            servers=app.servers,
        )
        for path, operations in schema["paths"].items():
            if not path.startswith("/api/v1/"):
                continue
            for method, operation in operations.items():
                if method not in {"get", "post", "put", "patch", "delete", "head"}:
                    continue
                response = operation.setdefault("responses", {}).setdefault(
                    "429",
                    {
                        "description": "Забагато запитів",
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorResponse"}}},
                    },
                )
                response.setdefault("headers", {}).update(
                    {
                        "Retry-After": {
                            "description": "Секунди до повторної спроби",
                            "schema": {"type": "integer", "minimum": 1},
                        },
                        "X-Request-ID": {
                            "description": "Ідентифікатор запиту",
                            "schema": {"type": "string"},
                        },
                    }
                )
        app.openapi_schema = schema
    return app.openapi_schema


app.openapi = rate_limited_openapi

# Усі API-маршрути вже зареєстровано: збірка фронтенду (якщо є, див. frontend_site.py) обробляє лише решту шляхів.
mount_frontend(app)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("src.api.main:app", host=os.getenv("API_HOST", "127.0.0.1"), port=3000, reload=True)
