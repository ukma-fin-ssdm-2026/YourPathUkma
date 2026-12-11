# Використання ШІ: Antigravity (Gemini 4 Hydrogen) додав фільтрацію невалідних альтернатив; перевірка: pytest, Ruff.
# Використання ШІ: Codex пов’язав логування рейтингу з задачею; перевірка: pytest.
# Використання ШІ: Codex перевірив триместр дисципліни; перевірка: pytest.
# Використання ШІ: Codex захистив виконання токеном і дедлайном; перевірка: pytest.
# Використання ШІ: Codex підключив незмінний знімок до worker; перевірка: pytest.
# Використання ШІ: Codex підключив кешований семантичний рейтинг із fallback; перевірка: pytest.
# Використання ШІ: Codex додав відбір і перевірку надісланих ID; перевірка: pytest.
# Використання ШІ: Codex доповнив облік годин і кредитів #291; перевірка: pytest і лінтери.
"""
Головний адаптер AI-генерації: оркеструє промпт → LLM → парсинг → серверна валідація → збереження.

Серверна пост-валідація (незалежно від відповіді LLM):
- Небажані викладачі справді виключені; якщо ні — UNWANTED_INSTRUCTOR_UNAVOIDABLE (FR-005, FR-006)
- Ліміт вільного вибору ≤ 25 кредитів за всі роки (FR-010)
- Усі course_id у відповіді існують у БД і є ELECTIVE
- Кількість альтернатив: 2–3 на слот (FR-009)
- Нормативні дисципліни деканату не потрапляють до слотів

Використання ШІ: файл створено за допомогою Antigravity (Claude Sonnet 4.6, Google DeepMind)
за requirements.md (FR-005, FR-006, FR-009, FR-010, REL-001, PERF-001),
AGENTS.md §5 та існуючими моделями БД. Перевірено: pytest tests/test_ai_worker.py, ruff check src/ai/adapter.py.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import enums as db_enums
from ..db.models.ai import PlanGeneration, PlanGenerationNotice
from ..db.models.alternatives import PlanAlternative
from ..db.models.catalog import Course
from ..db.models.history import AcademicRecord
from ..db.models.plans import IndividualPlan, PlanItem
from ..db.session import session_factory
from . import llm_client, response_parser
from .jobs import claim_generation
from .llm_client import LLMError
from .prompt_builder import build_context, build_prompt_parts
from .response_parser import LLMResponse, ParseError
from .selection import TRIMESTERS, SelectionError, prepare_context, seasons
from .semantic import semantic_scores
from .validation import validate_ai_items

logger = logging.getLogger("yourpath.ai.adapter")

FREE_ELECTIVE_LIMIT = 25.0


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _fetch_course_map(db: Session, course_ids: list[int]) -> dict[int, Course]:
    """Завантажує дисципліни з БД за списком id."""
    if not course_ids:
        return {}
    courses = db.scalars(select(Course).where(Course.id.in_(course_ids)).with_for_update()).all()
    return {c.id: c for c in courses}


def _used_free_choice_credits(db: Session, student_id: int, exclude_plan_id: int | None = None) -> float:
    """Рахує вже використані кредити вільного вибору за всі роки (крім поточного плану)."""
    records = db.scalars(
        select(AcademicRecord).where(
            AcademicRecord.student_id == student_id,
            AcademicRecord.category == db_enums.AcademicCategory.FREE_CHOICE,
        )
    ).all()
    return sum(r.credits for r in records)


def _validate_and_save(
    db: Session,
    generation: PlanGeneration,
    llm_response: LLMResponse,
    ctx,
    attempts: int,
) -> IndividualPlan:
    """
    Серверна пост-валідація відповіді LLM і збереження плану.
    Кидає ValueError при критичних порушеннях.
    """
    plan_items_data = llm_response.plan
    all_course_ids = [item.course_id for item in plan_items_data]
    for slot in llm_response.alternatives:
        for alt in slot.alternatives:
            all_course_ids.append(alt.course_id)

    # Перевірка: всі course_id існують і є ELECTIVE
    course_map = _fetch_course_map(db, list(set(all_course_ids)))
    invalid_ids = [cid for cid in all_course_ids if cid not in course_map]
    if invalid_ids:
        raise ValueError(f"LLM повернув неіснуючі course_id: {sorted(set(invalid_ids))}")

    normative_in_plan = [
        cid
        for cid in [item.course_id for item in plan_items_data]
        if course_map.get(cid) and course_map[cid].kind == db_enums.CourseKind.NORMATIVE
    ]
    if normative_in_plan:
        raise ValueError(f"LLM включив нормативні дисципліни у вибіркові слоти: {normative_in_plan}")

    if any(
        course.kind != db_enums.CourseKind.ELECTIVE or course.publication_status != db_enums.PublicationStatus.PUBLISHED
        for course in course_map.values()
    ):
        raise ValueError("Каталог змінився під час генерації. Повторіть запуск.")

    allowed_ids = {c.id for c in ctx.available_courses}
    if set(all_course_ids) - allowed_ids:
        raise ValueError("LLM повернув дисципліни поза відібраним каталогом")

    current = build_context(
        db,
        generation.student_id,
        generation.academic_year,
        preferences_snapshot=generation.preferences_snapshot["preferences"],
    )
    before = {course.id: course for course in ctx.available_courses}
    after = {course.id: course for course in current.available_courses}

    def catalog_facts(course):
        return (
            course.id,
            course.title,
            course.credits,
            course.trimester,
            course.recommended_year,
            sorted(course.direction_ids),
            course.is_free_elective,
            sorted(course.instructor_ids),
            course.semesters,
            course.semester_mode,
        )

    if any(
        cid not in before or cid not in after or catalog_facts(before[cid]) != catalog_facts(after[cid])
        for cid in all_course_ids
    ):
        raise ValueError("Каталог змінився під час генерації. Повторіть запуск.")
    if any(
        set(getattr(ctx, field)) != set(getattr(current, field))
        for field in (
            "excluded_course_ids",
            "normative_course_ids",
            "history_professional_ids",
            "history_free_choice_ids",
        )
    ):
        raise ValueError("Дані студента змінилися під час генерації. Повторіть запуск.")

    # Перевірка нормативних дисциплін деканату
    normative_conflicts = [
        cid for cid in [item.course_id for item in plan_items_data] if cid in ctx.normative_course_ids
    ]
    if normative_conflicts:
        raise ValueError(f"LLM включив нормативні дисципліни деканату: {normative_conflicts}")

    # Серверна перевірка небажаних викладачів (FR-005, FR-006)
    notices: list[PlanGenerationNotice] = []
    unwanted_set = set(ctx.excluded_course_ids)
    for item in plan_items_data:
        if item.course_id in unwanted_set:
            # Перевіряємо чи є альтернативи без небажаних викладачів
            slot = next((s for s in llm_response.alternatives if s.for_course_id == item.course_id), None)
            has_safe_alt = slot and any(alt.course_id not in unwanted_set for alt in slot.alternatives)
            course = course_map.get(item.course_id)
            notice_msg = (
                f"Дисципліну «{course.title if course else item.course_id}» "
                f"викладає лише небажаний викладач" + ("" if has_safe_alt else " і безпечних альтернатив немає")
            )
            notices.append(
                PlanGenerationNotice(
                    code="UNWANTED_INSTRUCTOR_UNAVOIDABLE",
                    message=notice_msg,
                    course_id=item.course_id,
                )
            )
            logger.warning("UNWANTED_INSTRUCTOR_UNAVOIDABLE course_id=%d", item.course_id)

    from types import SimpleNamespace

    candidate_items = [
        SimpleNamespace(course_id=item.course_id, trimester=db_enums.Trimester(item.trimester).number)
        for item in plan_items_data
    ]
    validated_items = validate_ai_items(db, generation, ctx, candidate_items, course_map)
    valid_alternatives_by_course: dict[int, list] = {}
    for slot in llm_response.alternatives:
        indices = [i for i, item in enumerate(candidate_items) if item.course_id == slot.for_course_id]
        valid_alts = []
        for alternative in slot.alternatives:
            replaced = list(candidate_items)
            for index in indices:
                replaced[index] = SimpleNamespace(
                    course_id=alternative.course_id, trimester=candidate_items[index].trimester
                )
            try:
                validate_ai_items(db, generation, ctx, replaced, course_map)
            except ValueError:
                logger.info(
                    "Filtered invalid AI alternative: generation_id=%d for_course_id=%d alt_course_id=%d",
                    generation.id,
                    slot.for_course_id,
                    alternative.course_id,
                )
                continue
            valid_alts.append(alternative)
        valid_alternatives_by_course[slot.for_course_id] = valid_alts
        if len(valid_alts) < len(slot.alternatives):
            course = course_map.get(slot.for_course_id)
            title = course.title if course else str(slot.for_course_id)
            notices.append(
                PlanGenerationNotice(
                    code="ALTERNATIVES_FILTERED",
                    message=(
                        f"Частину альтернатив для «{title}» відфільтровано через академічні обмеження"
                        if valid_alts
                        else f"Доступних альтернатив для «{title}» без порушення обмежень не знайдено"
                    ),
                    course_id=slot.for_course_id,
                )
            )

    # Використання ШІ: Codex підключив перевірені семестрові кредити до AI-оцінки (#289). Перевірка: pytest.
    from ..services.plan_workload import evaluate_plan_workload

    evaluation = evaluate_plan_workload(
        db,
        generation.student_id,
        generation.academic_year,
        validated_items,
        ctx.load_levels,
    )
    if evaluation.errors:
        raise ValueError("; ".join(v.message for v in evaluation.errors))
    notices.extend(PlanGenerationNotice(code=v.code, message=v.message) for v in evaluation.warnings)
    levels = dict(ctx.load_levels)
    if ctx.student_course_year == 4:
        levels = {
            db_enums.Trimester.from_number(int(t)).value: w["level"] or "medium"
            for t, w in evaluation.workload_by_trimester.items()
        }

    # Використання ШІ: Codex відокремив AI-пропозицію від збережених планів (#293). Перевірка — pytest.
    plan = IndividualPlan(
        student_id=generation.student_id,
        academic_year=generation.academic_year,
        course_year=ctx.student_course_year,
        status=db_enums.PlanStatus.DRAFT,
        origin=db_enums.PlanOrigin.AI_GENERATED,
        is_saved=False,
        load_autumn=db_enums.LoadLevel(levels.get("autumn", "medium")),
        load_spring=db_enums.LoadLevel(levels.get("spring", "medium")),
        load_summer=db_enums.LoadLevel(levels.get("summer", "medium")),
    )
    db.add(plan)
    db.flush()  # щоб отримати plan.id

    # Збереження PlanItem
    items_map: dict[int, list[PlanItem]] = {}
    for item_data, validated in zip(plan_items_data, validated_items):
        course = course_map[item_data.course_id]
        category = (
            db_enums.PlanItemCategory.FREE_CHOICE
            if validated.is_free_elective
            else db_enums.PlanItemCategory.PROFESSIONAL
        )
        trimester = db_enums.Trimester(item_data.trimester)
        plan_item = PlanItem(
            plan_id=plan.id,
            course_id=item_data.course_id,
            course=course,
            trimester=trimester,
            category=category,
            ai_explanation=item_data.explanation,
        )
        db.add(plan_item)
        db.flush()
        items_map.setdefault(item_data.course_id, []).append(plan_item)

    # Перерахунок total_credits
    plan.total_credits = round(sum(i.credits for i in validated_items), 1)

    # Збереження PlanAlternative (FR-009)
    for slot in llm_response.alternatives:
        valid_alts = valid_alternatives_by_course.get(slot.for_course_id, [])
        for plan_item in items_map.get(slot.for_course_id, []):
            for rank, alt in enumerate(valid_alts, start=1):
                alternative = PlanAlternative(
                    plan_id=plan.id,
                    plan_item_id=plan_item.id,
                    course_id=alt.course_id,
                    trimester=plan_item.trimester,
                    explanation=alt.explanation,
                    rank=rank,
                )
                db.add(alternative)

    # Оновлення PlanGeneration
    generation.status = db_enums.GenerationStatus.SUCCEEDED
    generation.plan_id = plan.id
    generation.attempts = attempts
    generation.finished_at = _utcnow()
    generation.notices = notices

    if generation.deadline_at.timestamp() <= time.time():
        raise LLMError("Час генерації вичерпано", attempts, "AI_TIMEOUT")
    db.commit()
    logger.info("AI plan saved: plan_id=%d generation_id=%d", plan.id, generation.id)
    return plan


def run(generation_id: int) -> None:
    """
    Головна функція воркера. Завантажує generation, будує промпт, викликає LLM, зберігає план.
    При помилці після вичерпання retry — позначає generation як failed.
    REL-001: llm_client виконує ≥ 2 повторних спроби при помилці LLM.
    """
    SessionLocal = session_factory()
    attempts = 0
    started_at = time.monotonic()
    worker_token = claim_generation(generation_id)
    if worker_token is None:
        return

    with SessionLocal() as db:
        generation = db.get(PlanGeneration, generation_id)
        if generation is None:
            logger.error("Generation %d not found", generation_id)
            return
        if generation.status != db_enums.GenerationStatus.PENDING:
            logger.warning("Generation %d is not pending (status=%s), skipping", generation_id, generation.status)
            return

        if not generation.preferences_snapshot or generation.preferences_snapshot.get("version") != 1:
            _mark_failed(
                SessionLocal,
                generation_id,
                "SNAPSHOT_MISSING",
                "Побажання не збережено. Повторіть запуск генерації.",
                attempts,
                worker_token,
            )
            return
        snapshot = generation.preferences_snapshot["preferences"]
        deadline = generation.deadline_at.timestamp()

        logger.info("Starting AI generation: generation_id=%d", generation_id)

    try:
        # Збираємо контекст (read-only)
        with SessionLocal() as db:
            ctx = build_context(db, generation.student_id, generation.academic_year, preferences_snapshot=snapshot)

        ctx.semantic_scores = semantic_scores(
            ctx.direction_ids, [c.id for c in ctx.available_courses], generation_id=generation_id
        )
        before_count = len(ctx.available_courses)
        ctx = prepare_context(ctx, build_prompt_parts)
        system_prompt, user_prompt_full, sha256 = _split_prompt(ctx)
        logger.info(
            json.dumps(
                {
                    "generation_id": generation_id,
                    "stage": "selection",
                    "outcome": "succeeded",
                    "candidates_before": before_count,
                    "candidates_after": len(ctx.available_courses),
                }
            )
        )

        logger.info(
            "AI candidates by trimester: %s",
            {t: sum(t in seasons(c) for c in ctx.available_courses) for t in TRIMESTERS},
        )

        # Оновлюємо prompt_sha256
        with SessionLocal() as db:
            gen = db.get(PlanGeneration, generation_id, with_for_update=True)
            if (
                gen is None
                or gen.status != db_enums.GenerationStatus.PENDING
                or gen.worker_token != worker_token
                or gen.deadline_at.timestamp() <= time.time()
            ):
                return
            gen.prompt_sha256 = sha256
            db.commit()

        # Виклик LLM з retry (REL-001)
        raw_response, attempts = llm_client.generate(
            system_prompt, user_prompt_full, deadline=deadline, generation_id=generation_id
        )

        # Парсинг відповіді
        llm_response = response_parser.parse(raw_response)

        # Збереження
        with SessionLocal() as db:
            gen = db.get(PlanGeneration, generation_id, with_for_update=True)
            if (
                gen is None
                or gen.status != db_enums.GenerationStatus.PENDING
                or gen.worker_token != worker_token
                or gen.deadline_at.timestamp() <= time.time()
            ):
                return
            _validate_and_save(db, gen, llm_response, ctx, attempts)
            logger.info(
                json.dumps(
                    {
                        "generation_id": generation_id,
                        "stage": "finished",
                        "outcome": "succeeded",
                        "attempt": attempts,
                        "duration_ms": round((time.monotonic() - started_at) * 1000),
                    }
                )
            )

    except SelectionError as exc:
        _mark_failed(SessionLocal, generation_id, exc.code, str(exc), attempts, worker_token)

    except LLMError as exc:
        attempts = exc.attempts
        message = "Час генерації вичерпано" if exc.code == "AI_TIMEOUT" else "AI-сервіс недоступний"
        _mark_failed(SessionLocal, generation_id, exc.code, message, attempts, worker_token)
        logger.error("LLM unavailable for generation %d", generation_id)

    except ParseError:
        _mark_failed(
            SessionLocal, generation_id, "RESPONSE_PARSE_ERROR", "Некоректна відповідь AI", attempts, worker_token
        )
        logger.error("Parse error for generation %d", generation_id)

    except ValueError as exc:
        _mark_failed(SessionLocal, generation_id, "VALIDATION_ERROR", str(exc), attempts, worker_token)
        logger.error("Validation error for generation %d: %s", generation_id, exc)

    except Exception:
        _mark_failed(SessionLocal, generation_id, "INTERNAL_ERROR", "Помилка генерації плану", attempts, worker_token)
        logger.error("Unexpected error for generation %d", generation_id)


def _split_prompt(ctx) -> tuple[str, str, str]:
    """Розбиває повний промпт на system + user і повертає sha256."""
    system_part, user_part = build_prompt_parts(ctx)
    sha256 = hashlib.sha256((system_part + "\n\n" + user_part).encode("utf-8")).hexdigest()
    return system_part, user_part, sha256


def _extract_parts(ctx) -> tuple[str, str]:
    """Single prompt renderer shared with hashing and context budgeting."""
    return build_prompt_parts(ctx)


def _mark_failed(
    SessionLocal, generation_id: int, error_code: str, error_message: str, attempts: int, worker_token: str
) -> None:
    """Позначає генерацію як failed у БД."""
    try:
        with SessionLocal() as db:
            gen = db.get(PlanGeneration, generation_id, with_for_update=True)
            if gen and gen.status == db_enums.GenerationStatus.PENDING and gen.worker_token == worker_token:
                if gen.deadline_at.timestamp() <= time.time():
                    error_code = "AI_TIMEOUT"
                    error_message = "Час генерації вичерпано. Повторіть запуск."
                gen.status = db_enums.GenerationStatus.FAILED
                gen.error_code = error_code
                gen.error_message = error_message[:1000]
                gen.attempts = attempts
                gen.finished_at = _utcnow()
                db.commit()
                logger.info(
                    json.dumps(
                        {
                            "generation_id": generation_id,
                            "stage": "finished",
                            "outcome": "failed",
                            "attempt": attempts,
                            "error_code": error_code,
                            "duration_ms": (
                                max(0, round((time.time() - gen.claimed_at.timestamp()) * 1000))
                                if gen.claimed_at
                                else None
                            ),
                        }
                    )
                )
    except Exception:
        logger.error("Failed to mark generation %d as failed", generation_id)
