# Використання ШІ: Codex доповнив облік годин і кредитів #291; перевірка: pytest і лінтери.
"""
Ресурс «Дисципліни» (Disciplines): read-only каталог вибіркових і нормативних дисциплін (use-case 9).
Дані в реальній системі надходять із САЗ парсингом; тут — заглушки.

Використання ШІ: додано поле certificate_programs для відображення входження дисципліни
у сертифікатні програми (FR-013) за допомогою Antigravity (Gemini 2.5 Pro). Перевірка: pytest, ruff.
"""

from collections import defaultdict
from enum import Enum
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ...db.base import normalize_text
from ...db.enums import AcademicCategory, CourseKind, PublicationStatus
from ...db.models import Course, CourseDirection, CourseInstructor, Direction, Instructor
from ...db.models.catalog import CertificateProgram, CertificateProgramCourse
from ...db.models.users import StudentProfile
from ...db.session import get_db
from ...parser.bundle import SemesterFields
from ...services.course_classification import credit_category
from ...services.semester_offerings import available_offerings
from ..common import (
    ApiError,
    ErrorDetail,
    PaginationInfo,
    error_responses,
    get_current_student_id,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["Disciplines"],
    dependencies=[Depends(get_current_student_id)],
)


class DisciplineType(str, Enum):
    NORMATIVE = "normative"
    ELECTIVE = "elective"


class Discipline(BaseModel):
    id: int = Field(..., description="Унікальний ID дисципліни (як у каталозі САЗ)", examples=[101])
    title: str = Field(..., description="Назва дисципліни", examples=["Функціональне програмування"])
    description: str = Field(..., description="Короткий опис змісту")
    credit_category: Optional[AcademicCategory] = Field(None, description="Категорія за освітньою програмою")
    faculty: Optional[str] = Field(None, description="Факультет із каталогу САЗ")
    discipline_type: DisciplineType = Field(..., description="Нормативна (від деканату) або вибіркова")
    instructor: str = Field(..., description="Викладач", examples=["Петренко І. М."])
    recommended_year: int = Field(..., ge=1, le=4, description="Рекомендований рік навчання")
    trimester: int = Field(..., ge=1, le=3, description="Триместр (1 — осінь, 2 — весна, 3 — літо)")
    credits: float = Field(..., gt=0, description="Кількість кредитів ECTS")
    semesters: List[SemesterFields] = Field(
        default_factory=list, description="Семестрові кредити й контактні години на тиждень із САЗ"
    )
    semester_mode: Optional[Literal["unknown", "alternatives", "continuation"]] = None
    offerings: List["SemesterOffering"] = Field(default_factory=list)
    directions: List[str] = Field(
        default_factory=list,
        description="Тематичні напрямки дисципліни",
    )
    certificate_programs: List[str] = Field(
        default_factory=list,
        description="Сертифікатні програми, до яких входить дисципліна",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": 101,
                    "title": "Функціональне програмування",
                    "description": "Основи функціональної парадигми.",
                    "discipline_type": "elective",
                    "instructor": "Петренко І. М.",
                    "recommended_year": 2,
                    "trimester": 1,
                    "credits": 5.0,
                    "directions": ["Software Engineering", "Data Science"],
                }
            ]
        }
    )


class SemesterOffering(BaseModel):
    trimester: int = Field(ge=1, le=3)
    credits: float = Field(gt=0)
    weekly_hours: Optional[float] = None


class PaginatedDisciplinesResponse(BaseModel):
    disciplines: List[Discipline] = Field(..., description="Список дисциплін")
    pagination: PaginationInfo = Field(..., description="Метадані пагінації")


def _ordered_faculty(column):
    # These letters are out of Ukrainian alphabetical order in Unicode code-point order.
    for letter, after in (("ґ", "г~"), ("є", "е~"), ("і", "и~a"), ("ї", "и~b")):
        column = func.replace(func.replace(column, letter, after), letter.upper(), after.upper())
    return column


def to_discipline(course: Course, certificate_programs: Optional[List[str]] = None, specialty=None) -> Discipline:
    lecturers = [ci.instructor.full_name for ci in course.course_instructors]
    category = credit_category(course, specialty)
    return Discipline(
        id=course.id,
        credit_category=category,
        title=course.title,
        description=course.description,
        faculty=getattr(course, "faculty", None),
        discipline_type=DisciplineType.NORMATIVE if category == AcademicCategory.NORMATIVE else DisciplineType.ELECTIVE,
        instructor=", ".join(lecturers),
        recommended_year=course.recommended_year,
        trimester=course.trimester.number,
        credits=course.credits,
        semesters=course.semesters,
        semester_mode=getattr(course, "semester_mode", None) or "unknown",
        offerings=[
            SemesterOffering(trimester=o.trimester, credits=o.credits, weekly_hours=o.weekly_hours)
            for o in available_offerings(course)
        ],
        directions=[direction.name for direction in course.directions],
        certificate_programs=certificate_programs or [],
    )


@router.get(
    "/disciplines",
    response_model=PaginatedDisciplinesResponse,
    summary="Отримати каталог дисциплін",
    description="Каталог дисциплін із пошуком за назвою, фільтрами та offset-пагінацією.",
    responses={200: {"description": "Каталог отримано"}, **error_responses(401, 422)},
)
def list_disciplines(
    db: Session = Depends(get_db),
    student_id: int = Depends(get_current_student_id),
    limit: int = Query(20, ge=1, le=100, description="Максимальна кількість дисциплін на сторінку"),
    offset: int = Query(0, ge=0, description="Кількість дисциплін, які треба пропустити"),
    q: Optional[str] = Query(None, max_length=120, description="Частина назви дисципліни"),
    faculty: Optional[str] = Query(None, max_length=300, description="Назва факультету"),
    sort: Optional[Literal["faculty"]] = Query(None, description="Сортування за факультетом"),
    direction: Optional[str] = Query(
        None,
        min_length=2,
        max_length=50,
        description="Напрямок розвитку, напр. Data Science",
    ),
    trimester: Optional[int] = Query(None, ge=1, le=3, description="Триместр (1 — осінь, 2 — весна, 3 — літо)"),
    instructor: Optional[str] = Query(None, min_length=2, max_length=100, description="Частина імені викладача"),
    min_credits: Optional[float] = Query(None, ge=0, description="Мінімум кредитів"),
    max_credits: Optional[float] = Query(None, ge=0, description="Максимум кредитів"),
    recommended_year: Optional[int] = Query(None, ge=1, le=4, description="Рекомендований рік навчання"),
    discipline_type: Optional[DisciplineType] = Query(None, description="Тип дисципліни"),
):
    if min_credits is not None and max_credits is not None and min_credits > max_credits:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "Невалідні параметри запиту",
            [
                ErrorDetail(
                    field="min_credits",
                    message="min_credits не може бути більшим за max_credits",
                )
            ],
        )

    query = select(Course).where(Course.publication_status == PublicationStatus.PUBLISHED)
    if faculty and faculty.strip():
        query = query.where(Course.faculty == faculty.strip())
    if q and (title := normalize_text(q)):
        query = query.where(Course.title_normalized.contains(title, autoescape=True))
    if direction:
        query = query.where(
            Course.id.in_(
                select(CourseDirection.course_id)
                .join(Direction, Direction.id == CourseDirection.direction_id)
                .where(Direction.name_normalized == normalize_text(direction))
            )
        )
    if instructor:
        query = query.where(
            Course.id.in_(
                select(CourseInstructor.course_id)
                .join(Instructor, Instructor.id == CourseInstructor.instructor_id)
                .where(Instructor.full_name_normalized.contains(normalize_text(instructor), autoescape=True))
            )
        )
    if recommended_year:
        query = query.where(Course.recommended_year == recommended_year)
    if discipline_type:
        query = query.where(Course.kind == CourseKind(discipline_type.value))

    query = query.options(selectinload(Course.course_instructors), selectinload(Course.directions))
    if sort == "faculty":
        query = query.order_by(_ordered_faculty(Course.faculty).asc().nulls_last(), Course.title_normalized)
    query = query.order_by(Course.id)
    if trimester is not None or min_credits is not None or max_credits is not None:
        matching = [
            course
            for course in db.scalars(query).all()
            if any(
                (trimester is None or offering.trimester == trimester)
                and (min_credits is None or offering.credits >= min_credits)
                and (max_credits is None or offering.credits <= max_credits)
                for offering in available_offerings(course)
            )
        ]
        total, courses = len(matching), matching[offset : offset + limit]
    else:
        total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
        courses = db.scalars(query.offset(offset).limit(limit)).all()

    course_ids = [c.id for c in courses]
    cert_map: Dict[int, List[str]] = defaultdict(list)
    if course_ids:
        rows = db.execute(
            select(CertificateProgramCourse.course_id, CertificateProgram.title)
            .join(CertificateProgram, CertificateProgram.id == CertificateProgramCourse.program_id)
            .where(
                CertificateProgramCourse.course_id.in_(course_ids),
                CertificateProgram.hidden.is_(False),
            )
        ).all()
        for cid, title in rows:
            if cid is not None:
                cert_map[cid].append(title)

    profile = db.get(StudentProfile, student_id)
    specialty = profile.specialty if profile else None
    return PaginatedDisciplinesResponse(
        disciplines=[to_discipline(course, cert_map.get(course.id), specialty) for course in courses],
        pagination=PaginationInfo(
            limit=limit,
            offset=offset,
            total=total,
            has_more=(offset + limit) < total,
        ),
    )


class CatalogFacultiesResponse(BaseModel):
    faculties: list[str]


@router.get("/disciplines/faculties", response_model=CatalogFacultiesResponse, summary="Факультети каталогу")
def list_catalog_faculties(db: Session = Depends(get_db)):
    faculties = db.scalars(
        select(Course.faculty, _ordered_faculty(Course.faculty).label("faculty_order"))
        .where(
            Course.faculty.is_not(None),
            Course.publication_status == PublicationStatus.PUBLISHED,
            Course.kind == CourseKind.ELECTIVE,
        )
        .distinct()
        .order_by("faculty_order", Course.faculty)
    )
    return CatalogFacultiesResponse(faculties=list(faculties))


@router.get(
    "/disciplines/{discipline_id}",
    response_model=Discipline,
    summary="Отримати дисципліну за ID",
    description="Детальна інформація про дисципліну з каталогу.",
    responses={
        200: {"description": "Дисципліну знайдено"},
        **error_responses(
            401,
            404,
            422,
            overrides={404: ("DISCIPLINE_NOT_FOUND", "Дисципліну з ID 999 не знайдено")},
        ),
    },
)
def get_discipline(
    discipline_id: int = Path(..., gt=0, description="Унікальний ідентифікатор дисципліни", examples=[101]),
    db: Session = Depends(get_db),
    student_id: int = Depends(get_current_student_id),
):
    query = (
        select(Course)
        .where(Course.id == discipline_id, Course.publication_status == PublicationStatus.PUBLISHED)
        .options(selectinload(Course.course_instructors), selectinload(Course.directions))
    )
    course = db.scalar(query)
    if course is not None:
        cert_rows = db.scalars(
            select(CertificateProgram.title)
            .join(CertificateProgramCourse, CertificateProgramCourse.program_id == CertificateProgram.id)
            .where(
                CertificateProgramCourse.course_id == discipline_id,
                CertificateProgram.hidden.is_(False),
            )
        ).all()
        profile = db.get(StudentProfile, student_id)
        return to_discipline(course, list(cert_rows), profile.specialty if profile else None)
    raise ApiError(404, "DISCIPLINE_NOT_FOUND", f"Дисципліну з ID {discipline_id} не знайдено")
