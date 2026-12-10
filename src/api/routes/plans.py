# Використання ШІ: Codex додав машинні коди перевірок і попередження про недобір 240 ECTS (#288); перевірка: pytest.
# Використання ШІ: Codex узгодив видимість AI-пропозицій і вибір актуального плану (#293). Перевірка — pytest і OpenAPI.
# Використання ШІ: Codex обмежив подання до одного активного плану на рік (#288); перевірка: pytest.
# Використання ШІ: Codex включив нормативні кредити кандидата в прогноз #288; перевірка: pytest.
# Використання ШІ: Codex узгодив ознаку повної перевірки #288; перевірка: pytest і генерація OpenAPI.
# Використання ШІ: Codex додав прогноз програмних кредитів для #288; перевірка: регресія API.
# Використання ШІ: Codex додав повторну перевірку змін AI-плану; перевірка: pytest.
# Використання ШІ: Codex додав перевірку каталогу у validate; перевірка: pytest.
# Використання ШІ: Codex доповнив облік годин і кредитів #291; перевірка: pytest і лінтери.
"""
Ресурс «Індивідуальні плани» (Plans): CRUD, перевірка, подання, експорт.

Використання ШІ: файл доопрацьовано за допомогою Claude (Anthropic): єдиний формат помилок,
enum-и, бізнес-валідація з AGENTS.md (вільний вибір ≤ 25 кредитів, заборона «лише вільний вибір»,
унікальність дисциплін), статус 409 для не-чернеток, схема безпеки Bearer.
Перевірка: ручний запуск, перевірка кожної кінцевої точки у Swagger UI, звірка з docs/api/api-design.md.

Додатково (Claude, Anthropic): виклик enforce_plan_rules у create_plan і update_plan (серверна перевірка
прапорця вільного вибору проти каталогу, ліміт 25 кредитів за всі роки, заборона load_levels на 4 курсі);
видалено невикористані заглушки. Перевірка: tests/test_plan_rules.py, Black, flake8, bandit.

Додатково (Claude, Anthropic): розв'язано конфлікт злиття (submit і export збережено, заглушки видалено);
бізнес-правила винесено в plan_rules і збираються разом у enforce_plan_rules (усі порушення в одній 422,
а не лише перше з model_validator); submit перевіряє план через enforce_submit_rules (каталог, деканат, ліміти);
title елемента до 300 символів (як у БД); кредити округлюються до 0.1. Перевірка: ручний огляд, pytest і
лінтери запустити перед комітом.

Доповнено за допомогою Antigravity (Gemini 2.5 Flash, Google DeepMind): додано PlanAlternativeResponse,
поля ai_explanation та alternatives у відповідь плану (FR-009, contract.md §3.4). Перевірка: pytest.
Codex додав блокування плану під час зміни, видалення й подання. Перевірка: pytest на PostgreSQL.
Codex поєднав блокування з перевірками курсу й каталогу та уточнив відповіді експорту.
Перевірка: регресійні тести та генерація OpenAPI.
Використання ШІ: реалізовано генерацію та експорт плану в PDF (use-case 16, #296) за допомогою Antigravity
(Gemini 2.5 Pro, Google DeepMind). Перевірка: pytest (test_plan_export.py), ruff.
Використання ШІ: автоматичне призначення рівнів навантаження для 4 курсу в конструкторі (FR-003, #292)
реалізовано за допомогою Antigravity (Gemini 2.5 Pro). Перевірка: pytest, ruff.
Використання ШІ: узгодження обліку кредитів історії та планів, атомарне блокування lock_student_for_credits
у create/update/submit, підсумки та перевірка лімітів у validate_plan (issue #288)
реалізовано за допомогою Antigravity (Gemini 2.5 Pro). Перевірка: pytest, ruff.
Використання ШІ: журналювання відмов у доступі до чужого плану (SEC-001, #322) додав Claude Code (Anthropic).
Перевірка: tests/test_plan_access_audit.py, tests/test_nfr_sec001.py, pytest, ruff.
"""

from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...db import enums as db_enums
from ...db.models import Course, IndividualPlan
from ...db.models import PlanItem as PlanItemRow
from ...db.models.alternatives import PlanAlternative
from ...db.models.deanery import DeaneryPlanDocument
from ...db.models.users import StudentProfile, User
from ...db.session import get_db
from ...export.pdf_generator import generate_plan_pdf
from ...services import plan_rules
from ...services.plan_workload import evaluate_plan_workload, latest_parsed_document, semester_credits
from ...services.semester_offerings import validate_selection
from ..common import (
    MAX_DATABASE_ID,
    ApiError,
    ErrorDetail,
    PaginationInfo,
    error_responses,
    get_current_student_id,
    get_request_id,
)
from ..onboarding import get_onboarded_student
from ..plan_checks import (
    ACTIVE_PLAN_STATUSES,
    already_counted,
    archived_course_violations,
    conflicting_offering,
    credit_planning_issues,
    document_requirement_violations,
    documents_required,
    enforce_plan_rules,
    enforce_submit_rules,
    get_student_credit_summary,
    lock_student_for_credits,
    student_category_violations,
    student_course_categories,
)
from .admin.common import client_ip, write_audit

router = APIRouter(prefix="/api/v1", tags=["Plans"])

_PLAN_NOT_FOUND = ("PLAN_NOT_FOUND", "План з ID 5 не знайдено")
_PLAN_NOT_EDITABLE = ("PLAN_NOT_EDITABLE", "Редагувати можна лише план у статусі draft")
_PLAN_NOT_WITHDRAWABLE = ("PLAN_NOT_WITHDRAWABLE", "Повернути в чернетку можна лише актуальний план")
_PLAN_NOT_DELETABLE = ("PLAN_NOT_DELETABLE", "Видаляти можна лише план у статусі draft")

FREE_ELECTIVE_LIMIT = plan_rules.FREE_ELECTIVE_LIMIT


class PlanStatus(str, Enum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    AWAITING_DEANERY = "awaiting_deanery"
    APPROVED = "approved"


class LoadLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class LoadLevels(BaseModel):
    autumn: LoadLevel = Field(LoadLevel.MEDIUM, description="Навантаження на осінній триместр")
    spring: LoadLevel = Field(LoadLevel.MEDIUM, description="Навантаження на весняний триместр")
    summer: LoadLevel = Field(LoadLevel.MEDIUM, description="Навантаження на літній триместр")


class PlanAlternativeResponse(BaseModel):
    course_id: int = Field(..., gt=0, description="ID дисципліни з каталогу")
    title: str = Field(..., description="Назва дисципліни")
    trimester: int = Field(..., ge=1, le=3, description="Номер триместру (1–3)")
    credits: float = Field(..., ge=0, le=30, description="Кількість відомих кредитів; 0, якщо дані неповні")
    credits_complete: Optional[bool] = Field(None, description="Чи відомі кредити цього семестру")
    is_free_elective: bool = Field(False, description="Чи є дисципліна вільним вибором")
    rank: int = Field(..., ge=1, le=3, description="Порядок переваги від ШІ (1–3, FR-009)")
    ai_explanation: Optional[str] = Field(None, description="Пояснення ШІ")


class PlanItem(BaseModel):
    course_id: int = Field(
        ..., gt=0, le=MAX_DATABASE_ID, description="Унікальний ID дисципліни з каталогу САЗ", examples=[101]
    )
    title: str = Field(
        ...,
        min_length=2,
        max_length=300,
        description="Назва дисципліни",
        examples=["Функціональне програмування"],
    )
    trimester: int = Field(
        ...,
        ge=1,
        le=3,
        description="Номер триместру (1 — осінь, 2 — весна, 3 — літо)",
        examples=[1],
    )
    credits: float = Field(..., ge=0, le=30, description="Кредити ECTS; 0, якщо дані неповні", examples=[5.0])
    credits_complete: Optional[bool] = Field(None, description="Чи відомі кредити цього семестру")
    is_free_elective: bool = Field(False, description="Чи є дисципліна вільним вибором (ліміт 25 кредитів)")
    ai_explanation: Optional[str] = Field(None, description="Пояснення ШІ, чому дисципліна корисна")
    alternatives: List[PlanAlternativeResponse] = Field(
        default_factory=list, description="Альтернативні варіанти дисципліни (FR-009)"
    )


class RuleIssue(BaseModel):
    code: str = Field(
        ...,
        description="Машинозчитуваний код",
        examples=["FREE_ELECTIVE_LIMIT_EXCEEDED"],
    )
    message: str = Field(..., description="Повідомлення українською")
    field: Optional[str] = Field(None, description="Поле, до якого належить порушення, або null")


def collect_rule_errors(items: List[PlanItem]) -> List[RuleIssue]:
    """Бізнес-правила плану, яким не потрібні БД чи каталог (contract.md, §2.4). Правила лежать у plan_rules."""
    violations = plan_rules.check_duplicate_courses([(item.course_id, item.trimester) for item in items])
    violations += plan_rules.check_not_only_free_electives([item.is_free_elective for item in items])
    violations += plan_rules.check_free_elective_in_plan(sum(item.credits for item in items if item.is_free_elective))
    return [RuleIssue(code=v.code, message=v.message, field=v.field) for v in violations]


class PlanPayload(BaseModel):
    """Тіло плану без бізнес-перевірок: його приймає і POST /plans/validate, який має повертати 200."""

    academic_year: int = Field(..., ge=2024, le=2030, description="Навчальний рік", examples=[2026])
    course: int = Field(
        ...,
        ge=2,
        le=4,
        description="Курс навчання (на 1 курсі план формує деканат)",
        examples=[2],
    )
    load_levels: LoadLevels = Field(default_factory=LoadLevels, description="Навантаження по триместрах")
    allow_extended_credits: bool = Field(
        False,
        description="Лише 4 курс: деканат дозволив до 62,5 кр. на рік замість типових 60 (на інших курсах ігнорується)",
    )
    items: List[PlanItem] = Field(..., min_length=1, max_length=30, description="Список вибіркових дисциплін")


class CreatePlanRequest(PlanPayload):
    """Тіло POST/PUT /plans. Бізнес-правила перевіряє enforce_plan_rules, щоб повернути всі порушення разом."""


class PlanNormativeCourse(BaseModel):
    course_id: int | None
    raw_title: str
    trimester: int
    credits: float


class PlanResponse(BaseModel):
    deanery_document_id: int | None = None
    normative_courses: list[PlanNormativeCourse] = Field(default_factory=list)
    id: int = Field(..., description="Унікальний ідентифікатор індивідуального плану", examples=[1])
    student_id: int = Field(..., description="ID студента-власника", examples=[42])
    academic_year: int = Field(..., description="Навчальний рік", examples=[2026])
    course: int = Field(..., description="Курс навчання", examples=[2])
    load_levels: LoadLevels = Field(..., description="Навантаження по триместрах")
    allow_extended_credits: bool = Field(False, description="4 курс: дозволено до 62,5 кр. на рік")
    items: List[PlanItem] = Field(..., description="Вибіркові дисципліни плану")
    status: PlanStatus = Field(..., description="Статус плану")
    total_credits: float = Field(..., description="Сумарна кількість кредитів ECTS", examples=[8.0])
    free_elective_credits: float = Field(..., description="Кредити вільного вибору в плані", examples=[3.0])
    created_at: datetime = Field(..., description="Дата створення плану")

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": 1,
                    "student_id": 42,
                    "academic_year": 2026,
                    "course": 2,
                    "load_levels": {
                        "autumn": "medium",
                        "spring": "high",
                        "summer": "low",
                    },
                    "items": [
                        {
                            "course_id": 101,
                            "title": "Функціональне програмування",
                            "trimester": 1,
                            "credits": 5.0,
                            "is_free_elective": False,
                        }
                    ],
                    "status": "draft",
                    "total_credits": 5.0,
                    "free_elective_credits": 0.0,
                    "created_at": "2026-10-08T10:00:00Z",
                }
            ]
        }
    )


class PaginatedPlansResponse(BaseModel):
    plans: List[PlanResponse] = Field(..., description="Список індивідуальних планів")
    pagination: PaginationInfo = Field(..., description="Метадані пагінації")


class MissingWorkloadCourse(BaseModel):
    course_id: Optional[int] = None
    title: str
    source: str


class TrimesterWorkload(BaseModel):
    known_weekly_hours: float
    complete: bool
    missing_courses: List[MissingWorkloadCourse]
    level: Optional[str] = None


class PlanSummary(BaseModel):
    total_credits: float = Field(..., description="Кредити вибіркових дисциплін плану", examples=[8.0])
    free_elective_credits: float = Field(..., description="Кредити вільного вибору в плані", examples=[3.0])
    free_elective_used_all_years: float = Field(
        ..., description="Вільний вибір, використаний за всі роки", examples=[3.0]
    )
    free_elective_remaining: float = Field(
        ...,
        description="Скільки кредитів вільного вибору ще можна обрати",
        examples=[22.0],
    )
    total_credits_used_all_years: float = Field(..., description="Програмні кредити з урахуванням кандидата")
    professional_credits_used_all_years: float = Field(
        ..., description="Профорієнтовні кредити з урахуванням кандидата"
    )
    year_total_credits: float = Field(..., description="Сума кредитів за рік", examples=[8.0])
    credits_by_trimester: Dict[str, float] = Field(..., description="Кредити по триместрах (ключі 1, 2, 3)")
    workload_by_trimester: Dict[str, TrimesterWorkload] = Field(default_factory=dict)
    workload_complete: bool = False


class PlanValidationResponse(BaseModel):
    valid: bool = Field(
        ..., description="true, якщо немає помилок, документ деканату звірено й дані про навантаження повні"
    )
    errors: List[RuleIssue] = Field(..., description="Порушення правил")
    warnings: List[RuleIssue] = Field(..., description="Попередження")
    summary: PlanSummary = Field(..., description="Підсумок кредитів для індикаторів у конструкторі")


def _plan_items(plan: IndividualPlan) -> List[PlanItem]:
    from sqlalchemy.orm import object_session

    from ...services.course_classification import credit_category

    db = object_session(plan)
    has_alternatives = any(getattr(item, "alternatives", ()) for item in plan.items)
    profile = db.get(StudentProfile, plan.student_id) if db is not None and has_alternatives else None
    specialty = profile.specialty if profile else None
    return [
        PlanItem(
            course_id=item.course_id,
            title=item.course.title,
            trimester=item.trimester.number,
            credits=semester_credits(item.course, item.trimester.number) or 0,
            credits_complete=semester_credits(item.course, item.trimester.number) is not None,
            is_free_elective=item.category == db_enums.PlanItemCategory.FREE_CHOICE,
            ai_explanation=item.ai_explanation,
            alternatives=[
                PlanAlternativeResponse(
                    course_id=alt.course_id,
                    title=alt.course.title,
                    trimester=alt.trimester.number,
                    credits=semester_credits(alt.course, alt.trimester.number) or 0,
                    credits_complete=semester_credits(alt.course, alt.trimester.number) is not None,
                    is_free_elective=credit_category(alt.course, specialty) == db_enums.AcademicCategory.FREE_CHOICE,
                    rank=alt.rank,
                    ai_explanation=alt.explanation,
                )
                for alt in getattr(item, "alternatives", [])
            ],
        )
        for item in plan.items
    ]


def _to_response(plan: IndividualPlan) -> PlanResponse:
    """Перетворює ORM-план на PlanResponse з підрахунком кредитів."""
    items = _plan_items(plan)
    return PlanResponse(
        id=plan.id,
        deanery_document_id=plan.deanery_document_id,
        normative_courses=[
            PlanNormativeCourse(
                course_id=entry.course_id,
                raw_title=entry.raw_title,
                trimester=entry.trimester.number,
                credits=entry.credits,
            )
            for entry in (plan.deanery_document.normative_courses if plan.deanery_document else [])
        ],
        student_id=plan.student_id,
        academic_year=plan.academic_year,
        course=plan.course_year,
        load_levels=LoadLevels(
            autumn=plan.load_autumn.value,
            spring=plan.load_spring.value,
            summer=plan.load_summer.value,
        ),
        allow_extended_credits=plan.allow_extended_credits,
        items=items,
        status=PlanStatus(plan.status.value),
        total_credits=round(sum(item.credits for item in items), 1),
        free_elective_credits=round(sum(item.credits for item in items if item.is_free_elective), 1),
        created_at=plan.created_at,
    )


_PLAN_ACTIONS = {
    "GET": "plan.read",
    "PUT": "plan.update",
    "DELETE": "plan.delete",
    "POST": "plan.submit",
}


def _audit_denied_plan_access(db: Session, request: Request, plan_id: int, student_id: int) -> None:
    """SEC-001: відмову в доступі до чужого плану пишемо в журнал до того, як відповідь 403 скасує транзакцію."""
    path = request.url.path
    action = _PLAN_ACTIONS.get(request.method, "plan.access")
    if path.endswith("/export"):
        action = "plan.export"
    elif path.endswith("/withdraw"):
        action = "plan.withdraw"
    write_audit(
        db,
        actor_id=student_id,
        action=action,
        object_type="IndividualPlan",
        object_id=plan_id,
        outcome=db_enums.AuditOutcome.DENIED,
        ip=client_ip(request),
        request_id=get_request_id(request),
    )
    db.commit()


def _find_plan(
    db: Session, plan_id: int, student_id: int, request: Request, *, for_update: bool = False
) -> IndividualPlan:
    """Повертає план або кидає 404 / 403. Мутації блокують рядок до завершення транзакції.

    Лише відмова 403 (чужий план) журналюється; неіснуючий план (404) і доступ власника — ні.
    """
    plan = db.get(IndividualPlan, plan_id, with_for_update=for_update)
    if plan is None:
        raise ApiError(404, "PLAN_NOT_FOUND", f"План з ID {plan_id} не знайдено")
    if plan.student_id != student_id:
        _audit_denied_plan_access(db, request, plan_id, student_id)
        raise ApiError(403, "PLAN_FORBIDDEN", "Цей план належить іншому студенту")
    return plan


def _lock_student(db: Session, student_id: int) -> None:
    lock_student_for_credits(db, student_id)


def _check_catalog(db: Session, items: List[PlanItem]) -> Dict[int, Course]:
    """
    Звіряє елементи плану з каталогом (contract.md §2.4): дисципліна існує й опублікована, вона вибіркова,
    кредити й триместр збігаються. Порушення → 422 з деталями по кожному елементу.
    """
    ids = [item.course_id for item in items]
    courses = {
        course.id: course
        for course in db.scalars(
            select(Course).where(Course.id.in_(ids), Course.publication_status == db_enums.PublicationStatus.PUBLISHED)
        )
    }
    details: List[ErrorDetail] = []
    for index, item in enumerate(items):
        field = f"items.{index}.course_id"
        course = courses.get(item.course_id)
        if course is None:
            details.append(
                ErrorDetail(
                    field=field,
                    code="COURSE_NOT_FOUND",
                    message=f"COURSE_NOT_FOUND: дисципліни {item.course_id} немає в каталозі",
                )
            )
        elif course.kind == db_enums.CourseKind.NORMATIVE:
            details.append(
                ErrorDetail(
                    field=field,
                    code="NORMATIVE_NOT_ALLOWED",
                    message=f"NORMATIVE_NOT_ALLOWED: «{course.title}» — нормативна дисципліна",
                )
            )
        elif len({i.is_free_elective for i in items if i.course_id == course.id}) > 1:
            details.append(
                ErrorDetail(
                    field=field,
                    code="COURSE_CATEGORY_MISMATCH",
                    message="COURSE_CATEGORY_MISMATCH: категорії семестрів не збігаються",
                )
            )
        elif not validate_selection(course, [(i.trimester, i.credits) for i in items if i.course_id == course.id]):
            details.append(
                ErrorDetail(
                    field=field,
                    code="COURSE_DATA_MISMATCH",
                    message=(f"COURSE_DATA_MISMATCH: семестри або кредити «{course.title}» не відповідають каталогу"),
                )
            )
    if details:
        raise ApiError(422, "VALIDATION_ERROR", "План не відповідає каталогу дисциплін", details)
    return courses


def _check_course_year(course_year: int, profile: StudentProfile) -> None:
    """План не можна створити на курс, старший за поточний курс студента (can_create_plan)."""
    if course_year > profile.course_year:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "Курс плану перевищує курс студента",
            [
                ErrorDetail(
                    field="course",
                    message=f"COURSE_YEAR_EXCEEDED: студент навчається на {profile.course_year} курсі",
                )
            ],
        )


def _ensure_credits_up_to_date(plan: IndividualPlan, items: List[PlanItem], courses: Dict[int, Course]) -> None:
    """Збережені plan.total_credits мають збігатися з поточними кредитами каталогу, інакше 409."""
    current = round(sum(semester_credits(courses[item.course_id], item.trimester) or 0 for item in items), 1)
    stored = plan.total_credits or 0.0
    if abs(current - stored) > 0.05:
        raise ApiError(
            409,
            "PLAN_CATALOG_CHANGED",
            f"Кредити дисциплін у каталозі змінилися (у плані {stored}, у каталозі {current}). "
            "Оновіть план (PUT) перед поданням",
        )


def _apply_payload(
    db: Session,
    plan: IndividualPlan,
    payload: CreatePlanRequest,
    courses: Dict[int, Course],
    student_id: int,
) -> None:
    plan.academic_year = payload.academic_year
    plan.course_year = payload.course
    plan.allow_extended_credits = bool(payload.allow_extended_credits) and payload.course == 4
    if payload.course == 4:
        evaluation = evaluate_plan_workload(db, student_id, payload.academic_year, payload.items)
        levels = evaluation.workload_by_trimester
        plan.load_autumn = db_enums.LoadLevel(levels["1"]["level"] or "medium")
        plan.load_spring = db_enums.LoadLevel(levels["2"]["level"] or "medium")
        plan.load_summer = db_enums.LoadLevel(levels["3"]["level"] or "medium")
    else:
        plan.load_autumn = db_enums.LoadLevel(payload.load_levels.autumn.value)
        plan.load_spring = db_enums.LoadLevel(payload.load_levels.spring.value)
        plan.load_summer = db_enums.LoadLevel(payload.load_levels.summer.value)
    plan.total_credits = round(
        sum(semester_credits(courses[item.course_id], item.trimester) or 0 for item in payload.items), 1
    )
    existing_items = {(row.course_id, row.trimester.number): row for row in plan.items}
    rows = []
    for item in payload.items:
        existing = existing_items.get((item.course_id, item.trimester))
        row = PlanItemRow(
            course_id=item.course_id,
            course=courses[item.course_id],
            trimester=db_enums.Trimester.from_number(item.trimester),
            category=(
                db_enums.PlanItemCategory.FREE_CHOICE
                if item.is_free_elective
                else db_enums.PlanItemCategory.PROFESSIONAL
            ),
        )
        if existing is not None:
            row.ai_explanation = existing.ai_explanation
            row.alternatives = [
                PlanAlternative(
                    plan_id=plan.id,
                    course_id=alt.course_id,
                    trimester=alt.trimester,
                    explanation=alt.explanation,
                    rank=alt.rank,
                )
                for alt in existing.alternatives
            ]
        rows.append(row)
    if existing_items:
        plan.items.clear()
        db.flush()
    plan.items = rows


@router.post(
    "/plans",
    response_model=PlanResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Створити новий індивідуальний план (чернетку)",
    description=(
        "Створює план вибіркових дисциплін для поточного студента. "
        "Серверна валідація: унікальність дисциплін, ліміт вільного вибору (25 кредитів), "
        "заборона плану лише з вільного вибору, конфлікт з нормативними дисциплінами деканату."
    ),
    responses={
        201: {"description": "План успішно створено"},
        **error_responses(
            401,
            409,
            422,
            overrides={409: ("ONBOARDING_REQUIRED", "Спершу вкажіть курс і спеціальність")},
        ),
    },
)
def create_plan(
    payload: CreatePlanRequest,
    response: Response,
    profile: StudentProfile = Depends(get_onboarded_student),
    db: Session = Depends(get_db),
):
    student_id = profile.user_id
    lock_student_for_credits(db, student_id)
    _check_course_year(payload.course, profile)
    courses = _check_catalog(db, payload.items)
    enforce_plan_rules(db, student_id, payload, courses)
    plan = IndividualPlan(student_id=student_id, status=db_enums.PlanStatus.DRAFT, origin=db_enums.PlanOrigin.MANUAL)
    _apply_payload(db, plan, payload, courses, student_id)
    db.add(plan)
    db.commit()
    response.headers["Location"] = f"/api/v1/plans/{plan.id}"
    return _to_response(plan)


@router.get(
    "/plans",
    response_model=PaginatedPlansResponse,
    summary="Отримати список планів студента",
    description="Повертає збережені плани студента з offset-пагінацією та фільтрами за статусом і навчальним роком.",
    responses={
        200: {"description": "Список планів отримано"},
        **error_responses(401, 422),
    },
)
def list_plans(
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
    limit: int = Query(20, ge=1, le=100, description="Максимальна кількість планів на сторінку"),
    offset: int = Query(0, ge=0, description="Кількість планів, які треба пропустити"),
    plan_status: Optional[PlanStatus] = Query(None, alias="status", description="Фільтр за статусом плану"),
    academic_year: Optional[int] = Query(None, ge=2024, le=2030, description="Фільтр за навчальним роком"),
):
    query = select(IndividualPlan).where(IndividualPlan.student_id == student_id, IndividualPlan.is_saved.is_(True))
    if plan_status:
        query = query.where(IndividualPlan.status == db_enums.PlanStatus(plan_status.value))
    if academic_year:
        query = query.where(IndividualPlan.academic_year == academic_year)

    total = db.scalar(select(func.count()).select_from(query.subquery()))
    plans = db.scalars(
        query.order_by(IndividualPlan.created_at.desc(), IndividualPlan.id.desc()).offset(offset).limit(limit)
    ).all()

    return PaginatedPlansResponse(
        plans=[_to_response(plan) for plan in plans],
        pagination=PaginationInfo(
            limit=limit,
            offset=offset,
            total=total,
            has_more=(offset + limit) < total,
        ),
    )


@router.get(
    "/plans/{plan_id}",
    response_model=PlanResponse,
    summary="Отримати план за ID",
    description="Детальна інформація про конкретний індивідуальний план поточного студента.",
    responses={
        200: {"description": "План знайдено"},
        **error_responses(401, 403, 404, 422, overrides={404: _PLAN_NOT_FOUND}),
    },
)
def get_plan(
    request: Request,
    plan_id: int = Path(..., gt=0, le=MAX_DATABASE_ID, description="Унікальний ідентифікатор плану", examples=[1]),
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    return _to_response(_find_plan(db, plan_id, student_id, request))


@router.put(
    "/plans/{plan_id}",
    response_model=PlanResponse,
    summary="Оновити індивідуальний план",
    description="Повне оновлення плану. Дозволено лише для планів у статусі `draft`, інакше — 409.",
    responses={
        200: {"description": "План успішно оновлено"},
        **error_responses(
            401,
            403,
            404,
            409,
            422,
            overrides={404: _PLAN_NOT_FOUND, 409: _PLAN_NOT_EDITABLE},
        ),
    },
)
def update_plan(
    request: Request,
    payload: CreatePlanRequest,
    plan_id: int = Path(..., gt=0, le=MAX_DATABASE_ID, description="Унікальний ідентифікатор плану", examples=[1]),
    save_draft: bool = Query(True, description="Додати чернетку до списків планів. False зберігає поточну видимість."),
    profile: StudentProfile = Depends(get_onboarded_student),
    db: Session = Depends(get_db),
):
    student_id = profile.user_id
    lock_student_for_credits(db, student_id)
    plan = _find_plan(db, plan_id, student_id, request, for_update=True)
    if plan.status != db_enums.PlanStatus.DRAFT:
        raise ApiError(409, "PLAN_NOT_EDITABLE", "Редагувати можна лише план у статусі draft")
    _check_course_year(payload.course, profile)
    courses = _check_catalog(db, payload.items)
    if plan.origin == db_enums.PlanOrigin.AI_GENERATED:
        from ...ai.prompt_builder import build_context
        from ...ai.validation import validate_ai_items
        from ...db.models.ai import PlanGeneration

        generation = db.scalar(
            select(PlanGeneration)
            .where(PlanGeneration.plan_id == plan.id, PlanGeneration.student_id == student_id)
            .order_by(PlanGeneration.id.desc())
        )
        if generation and generation.preferences_snapshot:
            ctx = build_context(db, student_id, plan.academic_year, generation.preferences_snapshot["preferences"])
            try:
                items = validate_ai_items(db, generation, ctx, payload.items, courses, exclude_plan_id=plan.id)
            except ValueError as exc:
                raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc
            payload = payload.model_copy(update={"items": items})
    enforce_plan_rules(db, student_id, payload, courses, exclude_plan_id=plan.id)
    _apply_payload(db, plan, payload, courses, student_id)
    if save_draft:
        plan.is_saved = True
    db.commit()
    return _to_response(plan)


@router.delete(
    "/plans/{plan_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Видалити індивідуальний план",
    description="Видаляє план, лише якщо він у статусі `draft`, інакше — 409.",
    responses={
        204: {"description": "План успішно видалено"},
        **error_responses(
            401,
            403,
            404,
            409,
            422,
            overrides={404: _PLAN_NOT_FOUND, 409: _PLAN_NOT_DELETABLE},
        ),
    },
)
def delete_plan(
    request: Request,
    plan_id: int = Path(..., gt=0, le=MAX_DATABASE_ID, description="Унікальний ідентифікатор плану", examples=[1]),
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    plan = _find_plan(db, plan_id, student_id, request, for_update=True)
    if plan.status != db_enums.PlanStatus.DRAFT:
        raise ApiError(409, "PLAN_NOT_DELETABLE", "Видаляти можна лише план у статусі draft")
    db.delete(plan)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/plans/validate",
    response_model=PlanValidationResponse,
    summary="Перевірити план без збереження",
    description=(
        "Для живих підказок у конструкторі. Завжди 200, якщо тіло відповідає схемі; "
        "порушення правил повертаються в `errors`. Підсумок вільного вибору враховує академічну історію. "
        "Перевірка каталогу, документа деканату та інших поданих планів виконується під час збереження й подання."
    ),
    responses={200: {"description": "Перевірку виконано"}, **error_responses(401, 422)},
)
def validate_plan(
    payload: PlanPayload,
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    catalog = {
        course.id: course
        for course in db.scalars(select(Course).where(Course.id.in_([item.course_id for item in payload.items])))
    }
    # Використання ШІ: Codex узгодив прогноз із серверними категоріями (#289). Перевірка: pytest.
    categories = student_course_categories(db, student_id, catalog)
    normalized = []
    for item in payload.items:
        course = catalog.get(item.course_id)
        credits = semester_credits(course, item.trimester) if course else None
        normalized.append(
            item.model_copy(
                update={
                    "credits": credits if credits is not None else 0.0,
                    "is_free_elective": categories.get(item.course_id) == db_enums.AcademicCategory.FREE_CHOICE,
                }
            )
        )
    errors = collect_rule_errors(normalized)
    try:
        _check_catalog(db, payload.items)
    except ApiError as exc:
        for detail in exc.details:
            code, _, message = detail.message.partition(": ")
            errors.append(RuleIssue(code=detail.code or code, message=message, field=detail.field))
    errors.extend(
        RuleIssue(code=v.code, message=v.message, field=v.field)
        for v in student_category_violations(payload.items, categories)
    )
    total = round(sum(item.credits for item in normalized), 1)
    free = round(sum(item.credits for item in normalized if item.is_free_elective), 1)
    credit_summary = get_student_credit_summary(db, student_id, candidate_academic_year=payload.academic_year)
    # Використання ШІ: Codex узгодив перевірку чернетки з обліком архівних PDF. Перевірка: pytest.
    errors.extend(
        RuleIssue(code=v.code, message=v.message, field=v.field)
        for v in archived_course_violations(credit_summary, normalized)
    )
    if not credit_summary.complete:
        errors.append(
            RuleIssue(code="CREDITS_DATA_INCOMPLETE", message="Бракує кредитів у зобов’язаннях", field="items")
        )
    for index, item in enumerate(normalized):
        if item.course_id in catalog and conflicting_offering(
            credit_summary, catalog[item.course_id], payload.academic_year, item.trimester, item.is_free_elective
        ):
            errors.append(
                RuleIssue(
                    code="COURSE_OFFERING_CONFLICT",
                    message="Інший варіант курсу вже є в активному плані",
                    field=f"items.{index}",
                )
            )
    new_items = [
        item
        for item in normalized
        if item.course_id not in catalog
        or not already_counted(credit_summary, catalog[item.course_id], payload.academic_year, item.trimester)
    ]
    new_free = round(sum(item.credits for item in new_items if item.is_free_elective), 1)
    new_professional = round(
        sum(
            item.credits
            for item in new_items
            if categories.get(item.course_id) == db_enums.AcademicCategory.PROFESSIONAL
        ),
        1,
    )
    new_total = round(sum(item.credits for item in new_items), 1)
    free_all_years = round(credit_summary.free_choice_used + new_free, 1)
    program_total = round(credit_summary.total_used + new_total, 1)

    for v in plan_rules.check_free_elective_total(new_free, credit_summary.free_choice_used):
        errors.append(RuleIssue(code=v.code, message=v.message, field=v.field))
    for v in plan_rules.check_total_program_credits(new_total, credit_summary.total_used):
        errors.append(RuleIssue(code=v.code, message=v.message, field=v.field))

    from ..plan_checks import normative_course_ids

    conflicts = plan_rules.check_deanery_conflicts(
        [(index, item.course_id) for index, item in enumerate(normalized)],
        normative_course_ids(db, student_id, payload.academic_year),
    )
    errors.extend(RuleIssue(code=v.code, message=v.message, field=v.field) for v in conflicts)
    evaluation = evaluate_plan_workload(
        db,
        student_id,
        payload.academic_year,
        normalized,
        None if payload.course == plan_rules.COURSE_WITHOUT_LOAD_CHOICE else payload.load_levels.model_dump(),
    )
    errors.extend(RuleIssue(code=v.code, message=v.message, field=v.field) for v in evaluation.errors)
    warnings = [RuleIssue(code=v.code, message=v.message, field=v.field) for v in evaluation.warnings]
    missing_documents = document_requirement_violations(db, student_id, payload.academic_year, payload.course)
    errors.extend(RuleIssue(code=v.code, message=v.message, field=v.field) for v in missing_documents)
    # Ліміт року й досяжність 240: досяжність лише коли відомі кредити всіх попередніх років (є всі документи)
    planning_errors, planning_warnings = credit_planning_issues(
        db,
        student_id,
        payload.academic_year,
        payload.course,
        evaluation.year_total_credits,
        payload.allow_extended_credits,
        credit_summary,
        data_complete=documents_required() and not missing_documents,
    )
    errors.extend(RuleIssue(code=v.code, message=v.message, field=v.field) for v in planning_errors)
    warnings.extend(RuleIssue(code=v.code, message=v.message, field=v.field) for v in planning_warnings)
    if payload.course == 4 and program_total < plan_rules.TOTAL_PROGRAM_CREDITS:
        warnings.append(
            RuleIssue(
                code="PROGRAM_CREDITS_BELOW_TARGET",
                message=(
                    f"За врахованими даними план дає {program_total:g} із {plan_rules.TOTAL_PROGRAM_CREDITS:g} "
                    "ECTS за програму. Наприкінці навчання має бути рівно 240 кредитів: це головне правило, "
                    f"тож додайте ще {plan_rules.TOTAL_PROGRAM_CREDITS - program_total:g} кр."
                ),
            )
        )

    return PlanValidationResponse(
        valid=not errors and evaluation.complete,
        errors=errors,
        warnings=warnings,
        summary=PlanSummary(
            total_credits=total,
            free_elective_credits=free,
            free_elective_used_all_years=free_all_years,
            free_elective_remaining=max(0.0, round(plan_rules.FREE_ELECTIVE_LIMIT - free_all_years, 1)),
            total_credits_used_all_years=program_total,
            professional_credits_used_all_years=round(credit_summary.professional_used + new_professional, 1),
            year_total_credits=evaluation.year_total_credits,
            credits_by_trimester=evaluation.credits_by_trimester,
            workload_by_trimester=evaluation.workload_by_trimester,
            workload_complete=evaluation.complete,
        ),
    )


@router.post(
    "/plans/{plan_id}/submit",
    response_model=PlanResponse,
    summary="Зробити індивідуальний план актуальним",
    description=(
        "Вибирає чернетку як актуальний план на навчальний рік (draft → submitted). "
        "Перевіряє нормативи. Кредити актуального плану враховуються в прогнозах наступних років."
    ),
    responses={
        200: {"description": "План зроблено актуальним"},
        **error_responses(
            401,
            403,
            404,
            409,
            422,
            overrides={
                404: _PLAN_NOT_FOUND,
                409: ("PLAN_NOT_SUBMITTABLE", "Зробити актуальною можна лише чернетку"),
                422: ("PLAN_VALIDATION_FAILED", "План не проходить перевірку нормативів"),
            },
        ),
    },
)
def submit_plan(
    request: Request,
    plan_id: int = Path(..., gt=0, le=MAX_DATABASE_ID, examples=[1]),
    profile: StudentProfile = Depends(get_onboarded_student),
    db: Session = Depends(get_db),
):
    student_id = profile.user_id
    _lock_student(db, student_id)  # перед перевіркою ліміту: див. _lock_student
    plan = _find_plan(db, plan_id, student_id, request, for_update=True)
    if plan.status != db_enums.PlanStatus.DRAFT:
        raise ApiError(409, "PLAN_NOT_SUBMITTABLE", "Зробити актуальною можна лише чернетку")

    _check_course_year(plan.course_year, profile)
    existing_plan_id = db.scalar(
        select(IndividualPlan.id)
        .where(
            IndividualPlan.student_id == student_id,
            IndividualPlan.academic_year == plan.academic_year,
            IndividualPlan.status.in_(ACTIVE_PLAN_STATUSES),
        )
        .limit(1)
    )
    if existing_plan_id is not None:
        raise ApiError(409, "ACTIVE_PLAN_ALREADY_EXISTS", "На цей навчальний рік уже є актуальний план")

    items = _plan_items(plan)
    courses = _check_catalog(db, items)  # дисципліну могли заархівувати чи змінити після створення чернетки
    _ensure_credits_up_to_date(plan, items, courses)
    enforce_submit_rules(db, plan, items, courses)
    document = latest_parsed_document(db, student_id, plan.academic_year)
    plan.deanery_document = document if document and document.normative_courses else None
    plan.status = db_enums.PlanStatus.SUBMITTED
    plan.is_saved = True
    db.commit()
    return _to_response(plan)


# Використання ШІ: Codex додав повернення актуального плану в чернетку (#356). Перевірка: pytest.
@router.post(
    "/plans/{plan_id}/withdraw",
    response_model=PlanResponse,
    summary="Повернути актуальний план у чернетку",
    description=(
        "Власник повертає план зі статусу submitted у draft. План лишається збереженим, "
        "а його кредити більше не враховуються в прогнозі."
    ),
    responses={
        200: {"description": "План повернуто в чернетку"},
        **error_responses(
            401,
            403,
            404,
            409,
            422,
            overrides={404: _PLAN_NOT_FOUND, 409: _PLAN_NOT_WITHDRAWABLE},
        ),
    },
)
def withdraw_plan(
    request: Request,
    plan_id: int = Path(..., gt=0, le=MAX_DATABASE_ID, examples=[1]),
    profile: StudentProfile = Depends(get_onboarded_student),
    db: Session = Depends(get_db),
):
    student_id = profile.user_id
    _lock_student(db, student_id)
    plan = _find_plan(db, plan_id, student_id, request, for_update=True)
    if plan.status != db_enums.PlanStatus.SUBMITTED:
        raise ApiError(409, *_PLAN_NOT_WITHDRAWABLE)

    plan.status = db_enums.PlanStatus.DRAFT
    plan.is_saved = True
    db.commit()
    return _to_response(plan)


@router.get(
    "/plans/{plan_id}/export",
    summary="Експорт плану в PDF",
    description=(
        "Фіксація і експорт плану у форматі PDF (use-case 16). "
        "Доступний для актуальних планів (submitted, awaiting_deanery, approved); чернетку експортувати не можна."
    ),
    responses={
        200: {
            "description": "PDF-файл індивідуального плану",
            "content": {"application/pdf": {}},
        },
        **error_responses(
            401,
            403,
            404,
            409,
            422,
            overrides={
                404: _PLAN_NOT_FOUND,
                409: ("PLAN_NOT_EXPORTABLE", "Експортувати можна лише актуальний план (не чернетку)"),
            },
        ),
    },
)
def export_plan(
    request: Request,
    plan_id: int = Path(..., gt=0, le=MAX_DATABASE_ID, examples=[1]),
    export_format: str = Query("pdf", alias="format", description="Формат експорту (поки лише pdf)"),
    student_id: int = Depends(get_current_student_id),
    db: Session = Depends(get_db),
):
    plan = _find_plan(db, plan_id, student_id, request)
    if plan.status == db_enums.PlanStatus.DRAFT:
        raise ApiError(409, "PLAN_NOT_EXPORTABLE", "Експортувати можна лише актуальний план (не чернетку)")

    if export_format.lower() != "pdf":
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "Невалідні вхідні дані",
            [ErrorDetail(field="format", message="Підтримується лише формат pdf")],
        )

    user = db.get(User, student_id)
    student_name = user.full_name if user else f"Студент #{student_id}"
    profile = user.student_profile if user else None
    specialty = profile.specialty if profile else None
    course_year = plan.course_year

    normative_courses = []
    if plan.deanery_document_id:
        doc = db.get(DeaneryPlanDocument, plan.deanery_document_id)
        if doc:
            normative_courses = doc.normative_courses

    pdf_bytes = generate_plan_pdf(
        plan=plan,
        student_name=student_name,
        specialty=specialty,
        course_year=course_year,
        normative_courses=normative_courses,
    )

    write_audit(
        db,
        actor_id=student_id,
        action="plan.export",
        object_type="IndividualPlan",
        object_id=plan.id,
        outcome=db_enums.AuditOutcome.ALLOWED,
        new_value={"format": "pdf", "size_bytes": len(pdf_bytes)},
        ip=client_ip(request),
        request_id=get_request_id(request),
    )
    db.commit()

    filename = f"план_{plan.academic_year}_{plan.academic_year + 1}.pdf"
    fallback = f"plan_{plan.academic_year}_{plan.academic_year + 1}.pdf"
    disposition = f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": disposition,
            "Content-Length": str(len(pdf_bytes)),
        },
    )
