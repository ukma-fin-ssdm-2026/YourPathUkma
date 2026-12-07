"""
Ресурс «Документи деканату» (Deanery documents): завантаження та перегляд (contract.md §3.6).

Запускається після відповіді 202 на POST /deanery-documents фоновий парсинг.

Використання ШІ: Codex додав перевірку довжини й безпечну видачу назви файлу;
Antigravity (Claude Sonnet 4.6, Google DeepMind) оптимізував GET /deanery-documents:
додано selectinload для усунення N+1 та параметри пагінації limit/offset (issue #218).
Antigravity (Gemini 4 Hydrogen) додав обмеження частоти завантажень (5 / 10 хв) до обробки файлу (#298).
Перевірка: регресії pytest на PostgreSQL та генерація OpenAPI.
"""

import hashlib
import logging
import re
from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Path, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session, selectinload

from ...db import enums as db_enums
from ...db.base import normalize_text, utcnow
from ...db.models import IndividualPlan
from ...db.models.admin import SyncJob
from ...db.models.catalog import Course
from ...db.models.deanery import DeaneryPlanDocument, NormativeCourseEntry
from ...db.models.history import AcademicRecord
from ...db.models.users import StudentProfile, User
from ...db.session import get_db, session_factory
from ...services.course_classification import credit_category
from ...services.deanery_parser import DocumentError, extract_document
from ...services.plan_workload import semester_credits
from ..common import MAX_DATABASE_ID, ApiError, error_responses, get_current_student_id
from ..rate_limiter import deanery_upload_limiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/deanery-documents", tags=["Deanery documents"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_FILENAME_LENGTH = 255


def _safe_filename(filename: str) -> str:
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r'[\x00-\x1f\x7f-\x9f"]', "", basename).strip()
    return name if name not in {"", ".", ".."} else "document"


# Магічні байти PDF та DOCX (ZIP).
_PDF_SIGNATURE = b"%PDF"
_DOCX_SIGNATURES = (b"PK\x03\x04",)


def _matches_signature(content: bytes, mime: db_enums.DocumentMimeType) -> bool:
    """Перевіряє, що початок файлу відповідає заявленому типу (а не лише розширенню чи MIME)."""
    if mime == db_enums.DocumentMimeType.PDF:
        return content.startswith(_PDF_SIGNATURE)
    return content.startswith(_DOCX_SIGNATURES)


class NormativeCourseResponse(BaseModel):
    course_id: Optional[int] = Field(None, description="null, якщо не знайдено в каталозі")
    raw_title: str
    trimester: int
    credits: float


class CatalogCandidateResponse(BaseModel):
    course_id: int
    saz_code: str
    title: str
    credits: float
    instructors: list[str]


class ResolveDocumentRowRequest(BaseModel):
    course_id: int = Field(gt=0, le=MAX_DATABASE_ID)


class DocumentRowResponse(BaseModel):
    # Використання ШІ: Codex відкрив категорію зіставлення для діаграми; перевірка тестами парсера.
    raw_title: str
    trimester: int | None
    credits: float | None
    weekly_hours: float | None
    raw_row: str
    error: str | None
    course_id: int | None = None
    component: str = "normative"
    category: db_enums.AcademicCategory | None = None
    saz_code: str | None = None
    catalog_credits: float | None = None
    warning: str | None = None
    candidates: list[CatalogCandidateResponse] = Field(default_factory=list)


class DeaneryDocumentResponse(BaseModel):
    id: int
    academic_year: int
    original_filename: str
    mime_type: str
    size_bytes: int
    parse_status: str
    parse_error: Optional[str] = None
    parse_rows: list[DocumentRowResponse] | None = None
    uploaded_at: datetime
    normative_courses: Optional[List[NormativeCourseResponse]] = None


class DeaneryDocumentsListResponse(BaseModel):
    deanery_documents: List[DeaneryDocumentResponse]


PARSE_TIMEOUT = timedelta(minutes=5)
INTERRUPTED = "Обробку перервано. Спробуйте розпізнати документ повторно."


def current_academic_year(today: Optional[date] = None) -> int:
    today = today or date.today()
    return today.year if today.month >= 9 else today.year - 1


def expire_pending(db: Session, student_id: int | None = None) -> None:
    query = update(DeaneryPlanDocument).where(
        DeaneryPlanDocument.parse_status == db_enums.DocumentParseStatus.PENDING,
        or_(DeaneryPlanDocument.parse_deadline.is_(None), DeaneryPlanDocument.parse_deadline <= utcnow()),
    )
    if student_id is not None:
        query = query.where(DeaneryPlanDocument.student_id == student_id)
    db.execute(query.values(parse_status=db_enums.DocumentParseStatus.FAILED, parse_error=INTERRUPTED))
    db.commit()


def expire_pending_documents() -> None:
    with session_factory()() as db:
        expire_pending(db)


def _assign_match(row, candidate):
    row["course_id"] = candidate["course_id"]
    row["category"] = candidate["category"]
    row["catalog_credits"] = candidate["credits"]
    row["error"] = None
    row["warning"] = (
        "У каталозі САЗ інша кількість кредитів. Збережено кредити з документа."
        if candidate["credits"] != row["credits"]
        else None
    )


def _match_rows(db, rows, *, historical=False, previous_rows=(), specialty=None):
    titles = {normalize_text(row.raw_title) for row in rows if not row.error and not row.saz_code}
    codes = {row.saz_code for row in rows if not row.error and row.saz_code}
    query = (
        select(Course)
        .options(selectinload(Course.course_instructors))
        .join(SyncJob, Course.last_sync_job_id == SyncJob.id)
        .where(
            SyncJob.source == db_enums.SyncSource.SAZ_CATALOG,
            or_(Course.title_normalized.in_(titles), Course.saz_code.in_(codes)),
        )
    )
    if not historical:
        query = query.where(Course.publication_status == db_enums.PublicationStatus.PUBLISHED)
    catalog = list(db.scalars(query))
    overrides = {
        (row["raw_row"], row["trimester"]): row["course_id"]
        for row in previous_rows
        if row.get("manually_matched") and row.get("course_id")
    }
    results, seen = [], set()
    for row in rows:
        result = asdict(row)
        if not row.error:
            candidates = []
            for course in catalog:
                same_course = (
                    course.saz_code == row.saz_code
                    if row.saz_code
                    else course.title_normalized == normalize_text(row.raw_title)
                )
                credits = semester_credits(course, row.trimester) if same_course else None
                if credits is None:
                    continue
                category = (
                    db_enums.AcademicCategory.NORMATIVE
                    if row.component == "normative"
                    else (credit_category(course, specialty))
                )
                candidates.append(
                    {
                        "course_id": course.id,
                        "saz_code": course.saz_code,
                        "title": course.title,
                        "credits": credits,
                        "category": category.value,
                        "instructors": [link.instructor.full_name for link in course.course_instructors],
                    }
                )
            result["candidates"] = candidates
            override = overrides.get((row.raw_row, row.trimester))
            chosen = next((candidate for candidate in candidates if candidate["course_id"] == override), None)
            if chosen:
                result["manually_matched"] = True
            elif len(candidates) == 1:
                chosen = candidates[0]
            if not candidates:
                result["error"] = "Не знайдено в каталозі САЗ для цього триместру"
            elif chosen is None:
                result["error"] = "Кілька збігів у каталозі САЗ"
            else:
                key = (chosen["course_id"], row.trimester)
                if key in seen:
                    result["error"] = "Дисципліна повторюється в цьому триместрі"
                else:
                    _assign_match(result, chosen)
                    seen.add(key)
        results.append(result)
    return results


def _store_courses(db, document, rows):
    document.normative_courses = [
        NormativeCourseEntry(
            course_id=row["course_id"],
            raw_title=row["raw_title"],
            credits=row["credits"],
            weekly_hours=row["weekly_hours"],
            trimester=db_enums.Trimester.from_number(row["trimester"]),
        )
        for row in rows
        if row["component"] == "normative"
    ]
    academic_year = current_academic_year()
    if document.academic_year >= academic_year:
        return
    profile = db.get(StudentProfile, document.student_id, with_for_update=True)
    if profile is None or profile.course_year is None:
        return
    course_year = profile.course_year - (academic_year - document.academic_year)
    if not 1 <= course_year <= 4 or not rows:
        return
    latest = db.scalar(
        select(DeaneryPlanDocument.id)
        .where(
            DeaneryPlanDocument.student_id == document.student_id,
            DeaneryPlanDocument.academic_year == document.academic_year,
        )
        .order_by(DeaneryPlanDocument.uploaded_at.desc(), DeaneryPlanDocument.id.desc())
        .limit(1)
    )
    if latest != document.id:
        return
    db.execute(
        delete(AcademicRecord).where(
            AcademicRecord.student_id == document.student_id,
            AcademicRecord.academic_year == document.academic_year,
            AcademicRecord.source == db_enums.RecordSource.DEANERY_DOCUMENT,
            AcademicRecord.verified.is_(False),
        )
    )
    taken = set(
        db.execute(
            select(AcademicRecord.course_id, AcademicRecord.trimester).where(
                AcademicRecord.student_id == document.student_id
            )
        ).all()
    )
    for row in rows:
        trimester = db_enums.Trimester.from_number(row["trimester"])
        key = (row["course_id"], trimester)
        if key not in taken:
            db.add(
                AcademicRecord(
                    student_id=document.student_id,
                    academic_year=document.academic_year,
                    course_year=course_year,
                    course_id=row["course_id"],
                    title=row["raw_title"],
                    credits=row["credits"],
                    trimester=trimester,
                    category=db_enums.AcademicCategory(row["category"]),
                    source=db_enums.RecordSource.DEANERY_DOCUMENT,
                    verified=False,
                    document_id=document.id,
                )
            )
            taken.add(key)


def process_document(document_id: int, deadline: datetime) -> None:
    with session_factory()() as db:
        document = db.get(DeaneryPlanDocument, document_id)
        if document is None or document.parse_deadline != deadline:
            return
        content, mime, expected_year = document.content, document.mime_type, document.academic_year
        student_id = document.student_id
        db.rollback()
        error, rows = None, []
        try:
            year, rows = extract_document(content, mime)
            if year != expected_year:
                error = "Навчальний рік документа не збігається з вибраним роком або його не знайдено"
            elif not rows:
                error = "У документі не знайдено нормативних дисциплін"
        except DocumentError as exc:
            error = str(exc)
        except Exception:
            logger.warning("Не вдалося прочитати документ деканату %s", document_id)
            error = "Файл пошкоджений або має непідтримувану структуру"
        profile = db.get(StudentProfile, student_id, with_for_update=True)
        document = db.get(DeaneryPlanDocument, document_id, with_for_update=True, populate_existing=True)
        if (
            document is None
            or document.parse_status != db_enums.DocumentParseStatus.PENDING
            or document.parse_deadline != deadline
            or utcnow() >= deadline
        ):
            return
        if error:
            document.parse_rows = [{**asdict(row), "error": row.error or error} for row in rows]
            document.parse_error = error
            document.parse_status = db_enums.DocumentParseStatus.FAILED
        else:
            document.parse_rows = _match_rows(
                db,
                rows,
                historical=expected_year < current_academic_year(),
                previous_rows=document.parse_rows or [],
                specialty=profile.specialty if profile else None,
            )
            _apply_reconciliation(db, document)
        db.commit()


def _apply_reconciliation(db, document):
    rows = document.parse_rows
    matched = [row for row in rows if row.get("course_id") is not None and not row["error"]]
    _store_courses(db, document, matched)
    has_unresolved = len(matched) != len(rows)
    document.parse_error = "Не всі дисципліни вдалося звірити з каталогом САЗ" if has_unresolved else None
    document.parse_status = (
        db_enums.DocumentParseStatus.FAILED if has_unresolved else db_enums.DocumentParseStatus.PARSED
    )


def _to_response(doc: DeaneryPlanDocument) -> DeaneryDocumentResponse:
    courses = None
    if doc.normative_courses:
        courses = [
            NormativeCourseResponse(
                course_id=nc.course_id,
                raw_title=nc.raw_title,
                trimester=nc.trimester.number,
                credits=nc.credits,
            )
            for nc in doc.normative_courses
        ]
    return DeaneryDocumentResponse(
        id=doc.id,
        academic_year=doc.academic_year,
        original_filename=doc.original_filename,
        mime_type=doc.mime_type.value,
        size_bytes=doc.size_bytes,
        parse_status=doc.parse_status.value,
        parse_error=doc.parse_error,
        uploaded_at=doc.uploaded_at,
        parse_rows=doc.parse_rows,
        normative_courses=courses,
    )


@router.post(
    "",
    response_model=DeaneryDocumentResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Завантажити документ деканату",
    description="Приймає PDF або DOCX до 10 МБ з назвою до 255 символів. Розпізнавання асинхронне.",
    responses={
        202: {"description": "Документ прийнято на обробку"},
        **error_responses(
            401,
            409,
            413,
            415,
            422,
            429,
            overrides={
                409: ("DOCUMENT_ALREADY_EXISTS", "За цей навчальний рік уже є документ"),
                413: ("FILE_TOO_LARGE", "Файл більший за 10 МБ"),
                415: ("UNSUPPORTED_FILE_TYPE", "Не PDF і не DOCX"),
                429: ("RATE_LIMITED", "Забагато завантажень, спробуйте пізніше"),
            },
        ),
    },
)
async def upload_document(
    response: Response,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    academic_year: int = Form(..., ge=2000, le=2030),
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    upload_limit = deanery_upload_limiter.check(f"usr:{student_id}")
    if not upload_limit.allowed:
        raise ApiError(
            429,
            "RATE_LIMITED",
            "Перевищено ліміт завантажень документів (максимум 5 за 10 хвилин)",
            headers={"Retry-After": str(upload_limit.retry_after)},
        )

    filename = file.filename or "document"
    if len(filename) > MAX_FILENAME_LENGTH:
        raise ApiError(422, "FILENAME_TOO_LONG", f"Назва файлу має містити не більше {MAX_FILENAME_LENGTH} символів")
    filename = _safe_filename(filename)

    # Читаємо не більше ліміту + 1 байт: великий файл не завантажується в пам'ять повністю
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    size = len(content)

    if size > MAX_UPLOAD_BYTES:
        raise ApiError(413, "FILE_TOO_LARGE", f"Файл більший за {MAX_UPLOAD_BYTES // (1024 * 1024)} МБ")
    if size == 0:
        raise ApiError(422, "EMPTY_FILE", "Файл порожній")

    mime_map = {
        "application/pdf": db_enums.DocumentMimeType.PDF,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": db_enums.DocumentMimeType.DOCX,
    }

    doc_mime = mime_map.get(file.content_type)
    if not doc_mime:
        if filename.lower().endswith(".pdf"):
            doc_mime = db_enums.DocumentMimeType.PDF
        elif filename.lower().endswith(".docx"):
            doc_mime = db_enums.DocumentMimeType.DOCX
        else:
            raise ApiError(415, "UNSUPPORTED_FILE_TYPE", "Дозволені лише файли PDF та DOCX")

    if not _matches_signature(content, doc_mime):
        raise ApiError(415, "UNSUPPORTED_FILE_TYPE", "Вміст файлу не відповідає заявленому типу PDF або DOCX")

    doc = DeaneryPlanDocument(
        student_id=student_id,
        academic_year=academic_year,
        original_filename=filename,
        mime_type=doc_mime,
        size_bytes=size,
        content=content,
        sha256=hashlib.sha256(content).hexdigest(),
        parse_status=db_enums.DocumentParseStatus.PENDING,
        uploaded_at=utcnow(),
        parse_deadline=utcnow() + PARSE_TIMEOUT,
    )
    # Serialize uploads by owner, including the first upload when no document row exists.
    if db.get_bind().dialect.name == "sqlite":
        db.execute(update(User).where(User.id == student_id).values(id=User.id))
    elif db.get(StudentProfile, student_id, with_for_update=True) is None:
        db.execute(select(User.id).where(User.id == student_id).with_for_update())
    existing = db.scalar(
        select(DeaneryPlanDocument.id)
        .where(
            DeaneryPlanDocument.student_id == student_id,
            DeaneryPlanDocument.academic_year == academic_year,
        )
        .limit(1)
    )
    if existing is not None:
        raise ApiError(409, "DOCUMENT_ALREADY_EXISTS", "Видаліть документ за цей рік перед завантаженням нового")
    db.add(doc)
    db.commit()
    db.refresh(doc)

    background_tasks.add_task(process_document, doc.id, doc.parse_deadline)

    response.headers["Location"] = f"/api/v1/deanery-documents/{doc.id}"
    return _to_response(doc)


@router.get(
    "",
    response_model=DeaneryDocumentsListResponse,
    summary="Отримати всі документи студента",
)
def list_documents(
    academic_year: Optional[int] = Query(None, description="Фільтр за навчальним роком"),
    limit: Optional[int] = Query(None, ge=1, le=100, description="Максимальна кількість документів"),
    offset: int = Query(0, ge=0, description="Зсув для пагінації"),
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    expire_pending(db, student_id)
    query = (
        select(DeaneryPlanDocument)
        .options(selectinload(DeaneryPlanDocument.normative_courses))
        .where(DeaneryPlanDocument.student_id == student_id)
        .order_by(DeaneryPlanDocument.uploaded_at.desc(), DeaneryPlanDocument.id.desc())
    )
    if academic_year:
        query = query.where(DeaneryPlanDocument.academic_year == academic_year)
    if offset:
        query = query.offset(offset)
    if limit is not None:
        query = query.limit(limit)

    docs = db.scalars(query).all()
    return DeaneryDocumentsListResponse(deanery_documents=[_to_response(d) for d in docs])


@router.get(
    "/{document_id}",
    response_model=DeaneryDocumentResponse,
    summary="Отримати документ та розпізнані дисципліни",
    responses={200: {"description": "Документ знайдено"}, **error_responses(401, 404, 422)},
)
def get_document(
    document_id: int = Path(..., gt=0, le=MAX_DATABASE_ID),
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    expire_pending(db, student_id)
    doc = db.get(DeaneryPlanDocument, document_id)
    if not doc or doc.student_id != student_id:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", "Документ не знайдено")
    return _to_response(doc)


@router.post(
    "/{document_id}/retry",
    response_model=DeaneryDocumentResponse,
    status_code=202,
    responses=error_responses(401, 404, 409, 422),
)
def retry_document(
    background_tasks: BackgroundTasks,
    document_id: int = Path(..., gt=0, le=MAX_DATABASE_ID),
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    expire_pending(db, student_id)
    doc = db.get(DeaneryPlanDocument, document_id, with_for_update=True)
    if doc is None or doc.student_id != student_id:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", "Документ не знайдено")
    linked = db.scalar(select(IndividualPlan.id).where(IndividualPlan.deanery_document_id == document_id).limit(1))
    if doc.parse_status != db_enums.DocumentParseStatus.FAILED or linked is not None:
        raise ApiError(409, "DOCUMENT_NOT_RETRYABLE", "Повторити можна лише невдалу обробку")
    doc.parse_status = db_enums.DocumentParseStatus.PENDING
    doc.parse_error = None
    doc.parse_deadline = utcnow() + PARSE_TIMEOUT
    db.commit()
    background_tasks.add_task(process_document, doc.id, doc.parse_deadline)
    return _to_response(doc)


@router.put(
    "/{document_id}/rows/{row_index}/match",
    response_model=DeaneryDocumentResponse,
    responses=error_responses(401, 404, 409, 422),
)
def resolve_document_row(
    payload: ResolveDocumentRowRequest,
    document_id: int = Path(..., gt=0, le=MAX_DATABASE_ID),
    row_index: int = Path(..., ge=0),
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    db.get(StudentProfile, student_id, with_for_update=True)
    doc = db.get(DeaneryPlanDocument, document_id, with_for_update=True)
    if doc is None or doc.student_id != student_id:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", "Документ не знайдено")
    if (
        doc.parse_status == db_enums.DocumentParseStatus.PENDING
        or db.scalar(select(IndividualPlan.id).where(IndividualPlan.deanery_document_id == document_id).limit(1))
        is not None
    ):
        raise ApiError(409, "DOCUMENT_MATCH_LOCKED", "Документ обробляється або використовується в поданому плані")
    rows = [row.copy() for row in doc.parse_rows or []]
    if row_index >= len(rows):
        raise ApiError(404, "DOCUMENT_ROW_NOT_FOUND", "Рядок документа не знайдено")
    row = rows[row_index]
    candidate = next((item for item in row.get("candidates", []) if item["course_id"] == payload.course_id), None)
    if candidate is None:
        raise ApiError(422, "INVALID_DOCUMENT_MATCH", "Оберіть дисципліну зі списку збігів")
    course = db.get(Course, payload.course_id)
    credits = semester_credits(course, row["trimester"]) if course else None
    if (
        credits is None
        or course.last_sync_job_id is None
        or course.saz_code != candidate["saz_code"]
        or (not row.get("saz_code") and course.title_normalized != normalize_text(row["raw_title"]))
        or (
            doc.academic_year >= current_academic_year()
            and course.publication_status != db_enums.PublicationStatus.PUBLISHED
        )
    ):
        raise ApiError(409, "DOCUMENT_MATCH_OUTDATED", "Каталог змінився. Повторіть розпізнавання")
    if any(
        other.get("course_id") == payload.course_id and other["trimester"] == row["trimester"]
        for index, other in enumerate(rows)
        if index != row_index
    ):
        raise ApiError(409, "DOCUMENT_DUPLICATE_MATCH", "Цю дисципліну вже зіставлено в цьому триместрі")
    _assign_match(row, {**candidate, "credits": credits})
    row["manually_matched"] = True
    doc.parse_rows = rows
    _apply_reconciliation(db, doc)
    db.commit()
    return _to_response(doc)


@router.get(
    "/{document_id}/file",
    summary="Завантажити оригінальний файл",
    description="Передає назву файлу в UTF-8 та запасну ASCII-назву в Content-Disposition.",
    responses={200: {"description": "Файл"}, **error_responses(401, 404, 422)},
)
def download_document_file(
    document_id: int = Path(..., gt=0, le=MAX_DATABASE_ID),
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    doc = db.get(DeaneryPlanDocument, document_id)
    if not doc or doc.student_id != student_id:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", "Документ не знайдено")

    is_pdf = doc.mime_type == db_enums.DocumentMimeType.PDF
    media_type = (
        "application/pdf" if is_pdf else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    filename = _safe_filename(doc.original_filename)
    fallback = (
        filename if filename.isascii() and "%" not in filename else ("document.pdf" if is_pdf else "document.docx")
    )
    disposition = f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"

    return Response(
        content=doc.content,
        media_type=media_type,
        headers={"Content-Disposition": disposition},
    )


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Видалити документ",
    responses={204: {"description": "Документ видалено"}, **error_responses(401, 404, 409, 422)},
)
def delete_document(
    document_id: int = Path(..., gt=0, le=MAX_DATABASE_ID),
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    doc = db.get(DeaneryPlanDocument, document_id)
    if not doc or doc.student_id != student_id:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", "Документ не знайдено")

    db.get(StudentProfile, student_id, with_for_update=True)
    # Перевіряємо, чи документ не прив'язаний до активних/використовуваних планів (DOCUMENT_IN_USE)
    used_in_plans = db.scalar(
        select(IndividualPlan.id).where(IndividualPlan.deanery_document_id == document_id).limit(1)
    )
    if used_in_plans is not None:
        raise ApiError(
            409, "DOCUMENT_IN_USE", "Неможливо видалити документ, оскільки він прив'язаний до навчального плану"
        )

    db.delete(doc)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
