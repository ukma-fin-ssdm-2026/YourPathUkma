# Використання ШІ: Codex додав структурований журнал рейтингу; перевірка: pytest.
# Використання ШІ: Codex додав кешування й fallback семантичного відбору; перевірка pytest/PostgreSQL.
"""Optional cache-only retrieval. Embedding network calls never occur during generation."""

import hashlib
import json
import logging
import os
import threading
import time

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..db import enums
from ..db.models.catalog import Course, Direction
from ..db.models.embeddings import EmbeddingCache
from ..db.session import session_factory
from .embeddings import EmbeddingError, cosine, embed_text, settings, valid_vector

logger = logging.getLogger("yourpath.ai.semantic")
_index_lock = threading.Lock()
TEXT_CHARS = 2000


def source_text(entity):
    description = " ".join((entity.description or "").split())[:TEXT_CHARS]
    if isinstance(entity, Direction):
        return f"task: search result | query: {entity.name} — {description}"
    return f"title: {entity.title} | text: {description}"


def cache_key(config, entity):
    # The credential is deliberately excluded: rotating it does not invalidate vectors.
    data = ["semantic-v1", config.base_url, config.model, config.dimensions, source_text(entity)]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


def cached_vectors(db, keys):
    found = {}
    unique = sorted(set(keys))
    for start in range(0, len(unique), 400):
        rows = db.scalars(select(EmbeddingCache).where(EmbeddingCache.cache_key.in_(unique[start : start + 400]))).all()
        found.update({row.cache_key: row.vector for row in rows})
    return found


def _ranking_event(generation_id, outcome, reason, count):
    logger.info(
        json.dumps(
            {
                "generation_id": generation_id,
                "stage": "semantic_ranking",
                "outcome": outcome,
                "reason": reason,
                "candidates": count,
            }
        )
    )


def semantic_scores(direction_ids, course_ids, *, generation_id=None):
    config = settings()
    if config is None or not direction_ids or not course_ids:
        reason = "not_configured" if config is None else ("no_directions" if not direction_ids else "no_candidates")
        _ranking_event(generation_id, "fallback", reason, len(course_ids))
        return {}
    try:
        with session_factory()() as db:
            directions = db.scalars(select(Direction).where(Direction.id.in_(direction_ids))).all()
            if len(directions) != len(set(direction_ids)):
                _ranking_event(generation_id, "fallback", "missing_direction", len(course_ids))
                return {}
            # Chunk ID predicates for SQLite too, even though production uses PostgreSQL.
            courses = []
            for start in range(0, len(course_ids), 400):
                courses.extend(db.scalars(select(Course).where(Course.id.in_(course_ids[start : start + 400]))).all())
            if len(courses) != len(set(course_ids)):
                _ranking_event(generation_id, "fallback", "missing_course", len(course_ids))
                return {}
            entities = directions + courses
            keys = {id(entity): cache_key(config, entity) for entity in entities}
            vectors = cached_vectors(db, list(keys.values()))
            if any(not valid_vector(vectors.get(keys[id(e)]), config.dimensions) for e in entities):
                _ranking_event(generation_id, "fallback", "incomplete_or_stale_cache", len(course_ids))
                return {}
            queries = [vectors[keys[id(d)]] for d in directions]
            result = {c.id: max(0.0, max(cosine(vectors[keys[id(c)]], q) for q in queries)) for c in courses}
            _ranking_event(generation_id, "applied", None, len(courses))
            return result
    except (SQLAlchemyError, ValueError, TypeError, OverflowError):
        _ranking_event(generation_id, "fallback", "cache_unavailable", len(course_ids))
        return {}


def refresh_embeddings(course_ids=None, direction_ids=None, *, limit=100, deadline_seconds=30, include_normative=False):
    """Bounded best-effort indexing. A failure cannot undo a committed catalog change."""
    config = settings()
    if config is None:
        return {"status": "disabled", "indexed": 0}
    if not _index_lock.acquire(blocking=False):
        return {"status": "busy", "indexed": 0}
    indexed = 0
    deadline = time.monotonic() + deadline_seconds
    try:
        with session_factory()() as db:
            query = select(Course).where(Course.publication_status == enums.PublicationStatus.PUBLISHED)
            if not include_normative:
                query = query.where(Course.kind == enums.CourseKind.ELECTIVE)
            if course_ids is not None:
                query = query.where(Course.id.in_(course_ids))
            courses = db.scalars(query.order_by(Course.id)).all()
            query = select(Direction)
            if direction_ids is not None:
                query = query.where(Direction.id.in_(direction_ids))
            entities = db.scalars(query.order_by(Direction.id)).all() + courses
            vectors = cached_vectors(db, [cache_key(config, e) for e in entities])
            for entity in entities:
                key = cache_key(config, entity)
                if valid_vector(vectors.get(key), config.dimensions):
                    continue
                if indexed >= limit or time.monotonic() >= deadline:
                    return {"status": "partial", "indexed": indexed}
                vector = embed_text(config, source_text(entity))
                row = db.get(EmbeddingCache, key)
                if row is not None:
                    row.vector = vector
                    db.commit()
                else:
                    try:
                        with db.begin_nested():
                            db.add(EmbeddingCache(cache_key=key, vector=vector))
                            db.flush()
                        db.commit()
                    except IntegrityError:
                        db.rollback()
                vectors[key] = vector
                indexed += 1
        return {"status": "ready", "indexed": indexed}
    except (EmbeddingError, SQLAlchemyError, ValueError, TypeError, OverflowError):
        logger.warning("Embedding index unavailable; generation keeps previous ranking")
        return {"status": "unavailable", "indexed": indexed}
    finally:
        _index_lock.release()


def schedule_refresh(background_tasks, *, course_ids=(), direction_ids=()):
    if settings() is not None:
        background_tasks.add_task(refresh_embeddings, list(course_ids), list(direction_ids))


def direction_suggestions_enabled():
    return os.getenv("DIRECTION_SUGGESTIONS_ENABLED", "0") == "1" and settings() is not None


def suggest_course_directions(db, course):
    config = settings()
    if config is None:
        return []
    directions = db.scalars(select(Direction).order_by(Direction.id)).all()
    if not directions:
        return []
    course_key = cache_key(config, course)
    keys = {direction.id: cache_key(config, direction) for direction in directions}
    refresh_embeddings([course.id], list(keys), include_normative=True)
    vectors = cached_vectors(db, [course_key, *keys.values()])
    course_vector = vectors.get(course_key)
    if not valid_vector(course_vector, config.dimensions):
        return []
    ranked = []
    for direction in directions:
        vector = vectors.get(keys[direction.id])
        if valid_vector(vector, config.dimensions):
            score = cosine(course_vector, vector)
            if score >= 0.45:
                ranked.append((direction.id, score))
    return sorted(ranked, key=lambda item: (-item[1], item[0]))[:3]
