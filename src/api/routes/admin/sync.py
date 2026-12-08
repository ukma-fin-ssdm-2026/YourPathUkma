# Використання ШІ: Codex додав best-effort кешування embeddings після модерації; перевірка: pytest.
# Використання ШІ: Codex доповнив облік годин і кредитів #291; перевірка: pytest і лінтери.
"""
Адмінка: запуск парсингу (SyncJob) і черга модерації (contract.md §3.9, ADR-002).

POST/GET /admin/sync-jobs, GET /admin/sync-jobs/{id},
GET /admin/moderation-items, POST /admin/moderation-items/{id}/approve|reject, POST .../bulk-review.

Зміна каталогу від парсера потрапляє в `courses` лише після схвалення. Формат `payload` елемента
модерації описано в `CoursePayload` нижче: перевірте, що парсер формує його саме так.

Для джерела `saz_catalog` задачу після відповіді підхоплює `src.parser.sync.run_sync_job` (BackgroundTasks) і
веде її `queued` -> `running` -> `succeeded`/`failed`. Вимкнути автозапуск: SAZ_AUTORUN=0.
Використання ШІ: імпорт каталогу та перевірку підключення САЗ додано Codex. Перевірка: pytest.
Використання ШІ: додано автоматичний перерахунок доступності сертифікатних програм
при схваленні змін каталогу через recalculate_certificate_programs_availability (Antigravity, Gemini 2.5 Pro).
Перевірка: pytest, ruff.

Використання ШІ: Codex додав перевірку персональної сесії САЗ. Перевірка: тести САЗ.

Для джерела `faculty_certificates` синхронізація виконується через
`src.parser.sync_certificates.run_certificates_sync_job` (BackgroundTasks)
з парсингом сайту сертифікатів, автоматичною звіркою та розрахунком доступності.
"""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ....ai.semantic import schedule_refresh
from ....db import enums as db_enums
from ....db.base import normalize_text, utcnow
from ....db.models.admin import ModerationItem, SyncJob
from ....db.models.catalog import Course, CourseInstructor, Instructor
from ....db.models.users import User
from ....db.session import get_db
from ....parser.bundle import MAX_BUNDLE_BYTES, CatalogBundle, SemesterFields, SpecialtyFields
from ....parser.config import autorun_enabled, load_settings, remote_login_enabled
from ....parser.fetcher import session_connected
from ....parser.sync import fail_stale_jobs, run_sync_job, stage_catalog
from ....parser.sync_certificates import run_certificates_sync_job
from ....services.certificates import recalculate_certificate_programs_availability
from ...common import ApiError, ErrorDetail, ErrorResponse, PaginationInfo, error_responses
from .common import client_ip, require_admin, write_audit

router = APIRouter(
    prefix="/api/v1/admin",
    tags=["Admin"],
    dependencies=[Depends(require_admin)],
)

_FORBIDDEN = ("FORBIDDEN_ROLE", "Потрібна роль адміністратора")
_JOB_NOT_FOUND = ("SYNC_JOB_NOT_FOUND", "Задачу синхронізації з ID 31 не знайдено")
_ITEM_NOT_FOUND = ("MODERATION_ITEM_NOT_FOUND", "Елемент модерації з ID 501 не знайдено")
_ITEM_REVIEWED = ("MODERATION_ITEM_ALREADY_REVIEWED", "Елемент модерації вже схвалено або відхилено")

_ADD_REQUIRED = ("saz_code", "title", "credits", "trimester", "recommended_year", "kind")


# ---------- Схеми ----------


class UserRef(BaseModel):
    id: int
    full_name: str


class SyncJobCreate(BaseModel):
    source: db_enums.SyncSource = Field(..., examples=["saz_catalog"])


class SyncJobResponse(BaseModel):
    id: int = Field(..., examples=[31])
    source: db_enums.SyncSource
    initiator: db_enums.SyncInitiator
    initiated_by: Optional[UserRef] = Field(None, description="null, якщо задачу запустив планувальник")
    status: db_enums.SyncJobStatus
    started_at: datetime
    finished_at: Optional[datetime] = None
    added_count: int
    updated_count: int
    error_message: Optional[str] = None


class PaginatedSyncJobs(BaseModel):
    sync_jobs: List[SyncJobResponse]
    pagination: PaginationInfo


class ModerationItemResponse(BaseModel):
    id: int = Field(..., examples=[501])
    sync_job_id: int
    course_id: Optional[int] = Field(None, description="null для change_type = add до схвалення")
    change_type: db_enums.ModerationChangeType
    payload: Dict[str, Any] = Field(..., description="Рендерити як текст: вміст із САЗ недовірений (R5, R7)")
    diff: Optional[Dict[str, Any]] = Field(None, description="null для add")
    status: db_enums.ModerationStatus
    reviewed_by: Optional[UserRef] = None
    reviewed_at: Optional[datetime] = None


class PaginatedModerationItems(BaseModel):
    moderation_items: List[ModerationItemResponse]
    pagination: PaginationInfo


class RejectRequest(BaseModel):
    reason: Optional[str] = Field(None, max_length=1000, description="Необов'язкова причина відхилення")


class ApproveRequest(BaseModel):
    semester_mode: Literal["unknown", "alternatives", "continuation"] = "unknown"


class BulkReviewRequest(BaseModel):
    item_ids: List[int] = Field(..., min_length=1, max_length=100)
    decision: Literal["approve", "reject"]


class SkippedItem(BaseModel):
    id: int
    code: str


class BulkReviewResponse(BaseModel):
    approved: List[int]
    rejected: List[int]
    skipped: List[SkippedItem]


class CoursePayload(BaseModel):
    """
    Очікуваний вміст `moderation_items.payload` для add/update (зайві ключі ігноруються).
    add: обов'язкові saz_code, title, credits, trimester (1–3), recommended_year (1–4), kind.
    update: будь-яка підмножина title, description, credits, trimester, recommended_year, kind, instructors.
    remove: payload не читається, дисципліна архівується.
    """

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    saz_code: Optional[str] = Field(None, min_length=1, max_length=64)
    title: Optional[str] = Field(None, min_length=2, max_length=300)
    faculty: Optional[str] = Field(None, max_length=300)
    specialties: Optional[list[SpecialtyFields]] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=20000)
    credits: Optional[float] = Field(None, gt=0, le=30)
    trimester: Optional[int] = Field(None, ge=1, le=3)
    recommended_year: Optional[int] = Field(None, ge=1, le=4)
    kind: Optional[db_enums.CourseKind] = None
    instructors: Optional[List[str]] = Field(None, description="Прізвища викладачів; None = не змінювати")
    semesters: Optional[List[SemesterFields]] = Field(None, max_length=12)
    semester_mode: Optional[Literal["unknown", "alternatives", "continuation"]] = None

    @field_validator("instructors")
    @classmethod
    def clean_instructors(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        if value is None:
            return None
        names = list(dict.fromkeys(name.strip()[:200] for name in value if name and name.strip()))
        return names[:20]


# ---------- Допоміжні функції ----------


def _users_by_id(db: Session, ids: set) -> Dict[int, User]:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))}


def _ref(users: Dict[int, User], user_id: Optional[int]) -> Optional[UserRef]:
    user = users.get(user_id) if user_id is not None else None
    return UserRef(id=user.id, full_name=user.full_name) if user else None


def _job_response(job: SyncJob, users: Dict[int, User]) -> SyncJobResponse:
    return SyncJobResponse(
        id=job.id,
        source=job.source,
        initiator=job.initiator,
        initiated_by=_ref(users, job.initiated_by),
        status=job.status,
        started_at=job.started_at,
        finished_at=job.finished_at,
        added_count=job.added_count,
        updated_count=job.updated_count,
        error_message=job.error_message,
    )


def _item_response(item: ModerationItem, users: Dict[int, User]) -> ModerationItemResponse:
    return ModerationItemResponse(
        id=item.id,
        sync_job_id=item.sync_job_id,
        course_id=item.course_id,
        change_type=item.change_type,
        payload=item.payload or {},
        diff=item.diff,
        status=item.status,
        reviewed_by=_ref(users, item.reviewed_by),
        reviewed_at=item.reviewed_at,
    )


def _payload_error(message: str, details: Optional[List[ErrorDetail]] = None) -> ApiError:
    return ApiError(422, "MODERATION_PAYLOAD_INVALID", message, details or [])


def _check_change(db: Session, item: ModerationItem) -> Tuple[Optional[Course], Optional[CoursePayload]]:
    if item.change_type == db_enums.ModerationChangeType.REMOVE:
        course = db.get(Course, item.course_id) if item.course_id else None
        if course is None:
            raise _payload_error("Дисципліну для архівації не знайдено в каталозі")
        return course, None

    try:
        data = CoursePayload.model_validate(item.payload or {})
    except ValidationError as exc:
        raise _payload_error(
            "Некоректний payload елемента модерації",
            [
                ErrorDetail(field=".".join(str(p) for p in e["loc"]) or "payload", message=e["msg"])
                for e in exc.errors()
            ],
        )

    if item.change_type == db_enums.ModerationChangeType.ADD:
        missing = [name for name in _ADD_REQUIRED if getattr(data, name) is None]
        if missing:
            raise _payload_error(
                "Для додавання дисципліни бракує полів",
                [ErrorDetail(field=name, message="Поле обов'язкове для change_type = add") for name in missing],
            )
        if db.scalar(select(Course.id).where(Course.saz_code == data.saz_code)) is not None:
            raise _payload_error(
                "Дисципліна з таким saz_code уже є в каталозі",
                [ErrorDetail(field="saz_code", message=f"saz_code {data.saz_code} уже використовується")],
            )
        return None, data

    course = db.get(Course, item.course_id) if item.course_id else None
    if course is None:
        raise _payload_error("Дисципліну для оновлення не знайдено в каталозі")
    return course, data


def _set_instructors(db: Session, course: Course, names: List[str]) -> None:
    """Прив'язує до дисципліни викладачів за іменем без урахування регістру; відсутніх створює."""
    linked: List[CourseInstructor] = []
    for name in names:
        key = normalize_text(name)
        instructor = db.scalar(select(Instructor).where(Instructor.full_name_normalized == key))
        if instructor is None:
            instructor = Instructor(full_name=name, full_name_normalized=key)
            db.add(instructor)
            db.flush()
        linked.append(CourseInstructor(instructor_id=instructor.id, role=db_enums.InstructorRole.LECTURER))
    course.course_instructors = linked


def _apply_change(db: Session, item: ModerationItem, course: Optional[Course], data: Optional[CoursePayload]) -> None:
    change = item.change_type
    if change == db_enums.ModerationChangeType.ADD:
        course = Course(
            saz_code=data.saz_code,
            title=data.title,
            title_normalized=normalize_text(data.title),
            faculty=data.faculty or None,
            program_categories=[entry.model_dump() for entry in data.specialties or []] or None,
            description=data.description or "",
            credits=data.credits,
            semesters=[s.model_dump(mode="json") for s in data.semesters or []],
            semester_mode=data.semester_mode or "unknown",
            trimester=db_enums.Trimester.from_number(data.trimester),
            recommended_year=data.recommended_year,
            kind=data.kind,
            publication_status=db_enums.PublicationStatus.PUBLISHED,
            last_sync_job_id=item.sync_job_id,
        )
        db.add(course)
        db.flush()
        if data.instructors:
            _set_instructors(db, course, data.instructors)
        item.course_id = course.id
    elif change == db_enums.ModerationChangeType.UPDATE:
        if data.faculty:
            course.faculty = data.faculty
        if data.specialties:
            course.program_categories = [entry.model_dump() for entry in data.specialties]
        if data.title is not None:
            course.title = data.title
            course.title_normalized = normalize_text(data.title)
        if data.description is not None:
            course.description = data.description
        if data.credits is not None:
            course.credits = data.credits
        if data.semesters is not None:
            course.semesters = [s.model_dump(mode="json") for s in data.semesters]
            course.semester_mode = data.semester_mode or "unknown"
        elif data.semester_mode is not None:
            course.semester_mode = data.semester_mode
        if data.trimester is not None:
            course.trimester = db_enums.Trimester.from_number(data.trimester)
        if data.recommended_year is not None:
            course.recommended_year = data.recommended_year
        if data.kind is not None:
            course.kind = data.kind
        if data.instructors is not None:
            _set_instructors(db, course, data.instructors)
        course.last_sync_job_id = item.sync_job_id
    else:  # REMOVE
        course.publication_status = db_enums.PublicationStatus.ARCHIVED
        course.last_sync_job_id = item.sync_job_id


def _review_item(
    db: Session,
    item_id: int,
    decision: Literal["approve", "reject"],
    admin: User,
    ip: Optional[str],
    reason: Optional[str] = None,
    semester_mode: Optional[str] = None,
) -> ModerationItem:
    item = db.get(ModerationItem, item_id)
    if item is None:
        raise ApiError(404, "MODERATION_ITEM_NOT_FOUND", f"Елемент модерації з ID {item_id} не знайдено")
    if item.status != db_enums.ModerationStatus.PENDING:
        raise ApiError(409, "MODERATION_ITEM_ALREADY_REVIEWED", "Елемент модерації вже схвалено або відхилено")

    course = data = None
    if decision == "approve":
        course, data = _check_change(db, item)
        if data is not None and semester_mode is not None:
            data.semester_mode = semester_mode

    new_status = db_enums.ModerationStatus.APPROVED if decision == "approve" else db_enums.ModerationStatus.REJECTED
    claimed = db.execute(
        update(ModerationItem)
        .where(ModerationItem.id == item.id, ModerationItem.status == db_enums.ModerationStatus.PENDING)
        .values(
            status=new_status,
            reviewed_by=admin.id,
            reviewed_at=utcnow(),
            review_reason=reason if decision == "reject" else None,
        )
    )
    if claimed.rowcount != 1:
        db.rollback()
        raise ApiError(409, "MODERATION_ITEM_ALREADY_REVIEWED", "Елемент модерації вже схвалено або відхилено")
    db.refresh(item)

    if decision == "approve":
        _apply_change(db, item, course, data)
        if data is not None and data.semester_mode is not None:
            item.payload = {**(item.payload or {}), "semester_mode": data.semester_mode}
        recalculate_certificate_programs_availability(db)
    write_audit(
        db,
        actor_id=admin.id,
        action=f"moderation.{decision}",
        object_type="ModerationItem",
        object_id=item.id,
        new_value={
            "change_type": item.change_type.value,
            "course_id": item.course_id,
            "sync_job_id": item.sync_job_id,
            "semester_mode": data.semester_mode if data else None,
        },
        ip=ip,
    )
    db.commit()
    return item


# ---------- SyncJob ----------


@router.post(
    "/sync-jobs",
    response_model=SyncJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Запустити парсинг",
    description="Створює задачу зі статусом `queued`. На джерело не більше однієї активної задачі (409).",
    responses={
        202: {"description": "Задачу поставлено в чергу"},
        503: {"model": ErrorResponse, "description": "Серверний парсинг САЗ вимкнено"},
        **error_responses(
            401,
            403,
            409,
            422,
            overrides={
                403: _FORBIDDEN,
                409: ("SYNC_JOB_ALREADY_RUNNING", "Для цього джерела вже виконується синхронізація"),
            },
        ),
    },
)
def start_sync_job(
    payload: SyncJobCreate,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    is_saz = payload.source == db_enums.SyncSource.SAZ_CATALOG
    if is_saz and not autorun_enabled():
        raise ApiError(503, "SAZ_LIVE_SYNC_DISABLED", "Серверний парсинг САЗ вимкнено. Імпортуйте файл каталогу.")
    if is_saz and remote_login_enabled():
        try:
            connected = session_connected(load_settings(owner_id=admin.id))
        except ValueError:
            raise ApiError(503, "SAZ_REMOTE_LOGIN_CONFIG", "Віддалений вхід до САЗ не налаштовано") from None
        if not connected:
            raise ApiError(409, "SAZ_SESSION_REQUIRED", "Підключіть САЗ перед запуском парсингу")
    fail_stale_jobs(db)
    conflict = ApiError(409, "SYNC_JOB_ALREADY_RUNNING", "Для цього джерела вже виконується синхронізація")
    active = db.scalar(
        select(SyncJob.id).where(
            SyncJob.source == payload.source,
            SyncJob.status.in_([db_enums.SyncJobStatus.QUEUED, db_enums.SyncJobStatus.RUNNING]),
        )
    )
    if active is not None:
        raise conflict

    job = SyncJob(
        source=payload.source,
        initiator=db_enums.SyncInitiator.ADMIN,
        initiated_by=admin.id,
        status=db_enums.SyncJobStatus.QUEUED,
    )
    db.add(job)
    try:
        db.flush()
        write_audit(
            db,
            actor_id=admin.id,
            action="sync_job.start",
            object_type="SyncJob",
            object_id=job.id,
            new_value={"source": payload.source.value},
            ip=client_ip(request),
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict
    response.headers["Location"] = f"/api/v1/admin/sync-jobs/{job.id}"
    if is_saz:
        background_tasks.add_task(run_sync_job, job.id)
    elif payload.source == db_enums.SyncSource.FACULTY_CERTIFICATES:
        background_tasks.add_task(run_certificates_sync_job, job.id)
    return _job_response(job, {admin.id: admin})


@router.post(
    "/sync-jobs/saz-import",
    response_model=SyncJobResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Імпортувати каталог САЗ",
    openapi_extra={
        "x-ai-usage": "Використання ШІ: Codex додав імпорт САЗ. Перевірка: pytest та генерація OpenAPI.",
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"type": "object", "description": "Файл експорту САЗ v1"}}},
        },
    },
    responses=error_responses(
        401,
        403,
        409,
        413,
        415,
        422,
        overrides={
            403: _FORBIDDEN,
            409: ("SYNC_JOB_ALREADY_RUNNING", "Для цього джерела вже виконується синхронізація"),
            413: ("FILE_TOO_LARGE", "Файл більший за 25 МіБ"),
            415: ("UNSUPPORTED_FILE_TYPE", "Потрібен файл JSON"),
            422: ("SAZ_BUNDLE_INVALID", "Некоректний файл каталогу САЗ"),
        },
    ),
)
async def import_saz_catalog(
    request: Request,
    response: Response,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise ApiError(415, "UNSUPPORTED_FILE_TYPE", "Потрібен файл JSON")
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_BUNDLE_BYTES:
            raise ApiError(413, "FILE_TOO_LARGE", "Файл більший за 25 МіБ")
        content.extend(chunk)
    return await run_in_threadpool(_import_saz_catalog, request, response, db, admin, content)


def _import_saz_catalog(request: Request, response: Response, db: Session, admin: User, content: bytearray):
    try:
        bundle = CatalogBundle.model_validate_json(content)
    except ValidationError:
        raise ApiError(422, "SAZ_BUNDLE_INVALID", "Некоректний файл каталогу САЗ") from None

    fail_stale_jobs(db)
    job = SyncJob(
        source=db_enums.SyncSource.SAZ_CATALOG,
        initiator=db_enums.SyncInitiator.ADMIN,
        initiated_by=admin.id,
        status=db_enums.SyncJobStatus.RUNNING,
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "SYNC_JOB_ALREADY_RUNNING", "Для цього джерела вже виконується синхронізація") from None

    write_audit(
        db,
        actor_id=admin.id,
        action="sync_job.start",
        object_type="SyncJob",
        object_id=job.id,
        new_value={"source": job.source.value, "mode": "import"},
        ip=client_ip(request),
    )
    stage_catalog(db, job, bundle)
    db.commit()
    response.headers["Location"] = f"/api/v1/admin/sync-jobs/{job.id}"
    return _job_response(job, {admin.id: admin})


@router.get(
    "/sync-jobs",
    response_model=PaginatedSyncJobs,
    summary="Журнал синхронізацій",
    description="Сортування за `started_at` за спаданням.",
    responses={200: {"description": "Журнал отримано"}, **error_responses(401, 403, 422, overrides={403: _FORBIDDEN})},
)
def list_sync_jobs(
    db: Session = Depends(get_db),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    source: Optional[db_enums.SyncSource] = Query(None),
    job_status: Optional[db_enums.SyncJobStatus] = Query(None, alias="status"),
):
    filters = []
    if source:
        filters.append(SyncJob.source == source)
    if job_status:
        filters.append(SyncJob.status == job_status)
    total = db.scalar(select(func.count(SyncJob.id)).where(*filters))
    jobs = db.scalars(
        select(SyncJob)
        .where(*filters)
        .order_by(SyncJob.started_at.desc(), SyncJob.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    users = _users_by_id(db, {j.initiated_by for j in jobs})
    return PaginatedSyncJobs(
        sync_jobs=[_job_response(j, users) for j in jobs],
        pagination=PaginationInfo(limit=limit, offset=offset, total=total, has_more=(offset + limit) < total),
    )


@router.get(
    "/sync-jobs/{job_id}",
    response_model=SyncJobResponse,
    summary="Деталі синхронізації",
    description=(
        "Сирий HTML-знімок (`raw_snapshot`) в API не повертається. Фронтенд опитує, доки статус `queued`/`running`."
    ),
    responses={
        200: {"description": "Задачу знайдено"},
        **error_responses(401, 403, 404, 422, overrides={403: _FORBIDDEN, 404: _JOB_NOT_FOUND}),
    },
)
def get_sync_job(job_id: int = Path(..., gt=0, examples=[31]), db: Session = Depends(get_db)):
    job = db.get(SyncJob, job_id)
    if job is None:
        raise ApiError(404, "SYNC_JOB_NOT_FOUND", f"Задачу синхронізації з ID {job_id} не знайдено")
    return _job_response(job, _users_by_id(db, {job.initiated_by}))


# ---------- Модерація ----------


@router.get(
    "/moderation-items",
    response_model=PaginatedModerationItems,
    summary="Черга модерації",
    description="За замовчуванням лише `pending`. Сортування за `id` зростанням: найстаріші першими.",
    responses={200: {"description": "Чергу отримано"}, **error_responses(401, 403, 422, overrides={403: _FORBIDDEN})},
)
def list_moderation_items(
    db: Session = Depends(get_db),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    item_status: db_enums.ModerationStatus = Query(db_enums.ModerationStatus.PENDING, alias="status"),
    sync_job_id: Optional[int] = Query(None, gt=0),
    change_type: Optional[db_enums.ModerationChangeType] = Query(None),
):
    filters = [ModerationItem.status == item_status]
    if sync_job_id:
        filters.append(ModerationItem.sync_job_id == sync_job_id)
    if change_type:
        filters.append(ModerationItem.change_type == change_type)
    total = db.scalar(select(func.count(ModerationItem.id)).where(*filters))
    items = db.scalars(
        select(ModerationItem).where(*filters).order_by(ModerationItem.id).offset(offset).limit(limit)
    ).all()
    users = _users_by_id(db, {i.reviewed_by for i in items})
    return PaginatedModerationItems(
        moderation_items=[_item_response(i, users) for i in items],
        pagination=PaginationInfo(limit=limit, offset=offset, total=total, has_more=(offset + limit) < total),
    )


@router.post(
    "/moderation-items/bulk-review",
    response_model=BulkReviewResponse,
    summary="Масово схвалити або відхилити",
    description=(
        "Кожен елемент обробляється окремо. Те, що не вдалося, повертається в `skipped` з кодом "
        "(`MODERATION_ITEM_NOT_FOUND`, `MODERATION_ITEM_ALREADY_REVIEWED`, `MODERATION_PAYLOAD_INVALID`)."
    ),
    responses={200: {"description": "Пакет оброблено"}, **error_responses(401, 403, 422, overrides={403: _FORBIDDEN})},
)
def bulk_review(
    payload: BulkReviewRequest,
    background_tasks: BackgroundTasks,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    ip = client_ip(request)
    approved: List[int] = []
    rejected: List[int] = []
    skipped: List[SkippedItem] = []
    for item_id in dict.fromkeys(payload.item_ids):
        try:
            with db.begin_nested():
                _review_item(db, item_id, payload.decision, admin, ip)
        except ApiError as exc:
            skipped.append(SkippedItem(id=item_id, code=exc.code))
        except IntegrityError:
            skipped.append(SkippedItem(id=item_id, code="CONFLICT"))
        except Exception:
            skipped.append(SkippedItem(id=item_id, code="INTERNAL_ERROR"))
        else:
            (approved if payload.decision == "approve" else rejected).append(item_id)
    db.commit()
    if approved:
        course_ids = list(db.scalars(select(ModerationItem.course_id).where(ModerationItem.id.in_(approved))))
        schedule_refresh(background_tasks, course_ids=[i for i in course_ids if i is not None])
    return BulkReviewResponse(approved=approved, rejected=rejected, skipped=skipped)


@router.post(
    "/moderation-items/{item_id}/approve",
    response_model=ModerationItemResponse,
    summary="Схвалити зміну",
    description=(
        "Застосовує зміну до каталогу: `add` створює дисципліну, `update` змінює поля, `remove` архівує. "
        "Якщо `payload` непридатний — 422 `MODERATION_PAYLOAD_INVALID`, елемент лишається `pending`."
    ),
    responses={
        200: {"description": "Зміну схвалено й застосовано"},
        **error_responses(
            401,
            403,
            404,
            409,
            422,
            overrides={403: _FORBIDDEN, 404: _ITEM_NOT_FOUND, 409: _ITEM_REVIEWED},
        ),
    },
)
def approve_item(
    request: Request,
    background_tasks: BackgroundTasks,
    payload: Optional[ApproveRequest] = None,
    item_id: int = Path(..., gt=0, examples=[501]),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        item = _review_item(
            db, item_id, "approve", admin, client_ip(request), semester_mode=payload.semester_mode if payload else None
        )
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "CONFLICT", "Каталог змінив інший запит, повторіть спробу")
    if item.course_id is not None:
        schedule_refresh(background_tasks, course_ids=(item.course_id,))
    return _item_response(item, {admin.id: admin})


@router.post(
    "/moderation-items/{item_id}/reject",
    response_model=ModerationItemResponse,
    summary="Відхилити зміну",
    description='Тіло необов\'язкове: `{ "reason": "..." }`. Каталог не змінюється.',
    responses={
        200: {"description": "Зміну відхилено"},
        **error_responses(
            401,
            403,
            404,
            409,
            422,
            overrides={403: _FORBIDDEN, 404: _ITEM_NOT_FOUND, 409: _ITEM_REVIEWED},
        ),
    },
)
def reject_item(
    request: Request,
    payload: Optional[RejectRequest] = None,
    item_id: int = Path(..., gt=0, examples=[501]),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    item = _review_item(db, item_id, "reject", admin, client_ip(request), reason=payload.reason if payload else None)
    return _item_response(item, {admin.id: admin})
