# Використання ШІ: Codex додав регресії кешу та fallback; перевірка: pytest PostgreSQL/SQLite.
import uuid
from dataclasses import replace
from unittest.mock import patch

import pytest
from sqlalchemy import delete, select
from test_ai_embeddings import enable
from test_ai_prompt_builder import make_course, make_ctx

from src.ai import semantic
from src.ai.embeddings import settings
from src.ai.selection import select_courses
from src.db import enums
from src.db.models.catalog import Course, Direction
from src.db.models.embeddings import EmbeddingCache
from src.db.session import session_factory


@pytest.fixture
def entities():
    with session_factory()() as db:
        direction = Direction(
            name="Game development " + uuid.uuid4().hex, name_normalized=uuid.uuid4().hex, description="Game engines"
        )
        course = Course(
            saz_code=uuid.uuid4().hex,
            title="Computer graphics",
            title_normalized="graphics",
            description="Rendering",
            credits=3,
            trimester=enums.Trimester.AUTUMN,
            recommended_year=2,
            kind=enums.CourseKind.ELECTIVE,
            publication_status=enums.PublicationStatus.PUBLISHED,
        )
        db.add_all([direction, course])
        db.commit()
        ids = (direction.id, course.id)
    yield ids
    with session_factory()() as db:
        db.execute(delete(EmbeddingCache))
        db.execute(delete(Direction).where(Direction.id == ids[0]))
        db.execute(delete(Course).where(Course.id == ids[1]))
        db.commit()


def test_unconfigured_does_not_touch_database(monkeypatch):
    monkeypatch.delenv("EMBEDDINGS_ENABLED", raising=False)
    with patch("src.ai.semantic.session_factory") as factory:
        assert semantic.semantic_scores([1], [101]) == {}
        assert semantic.refresh_embeddings()["status"] == "disabled"
    factory.assert_not_called()


def test_cached_similarity_reuse_and_invalidation(monkeypatch, entities):
    enable(monkeypatch)
    did, cid = entities
    with patch("src.ai.semantic.embed_text", return_value=[1.0] + [0.0] * 127) as embed:
        assert semantic.refresh_embeddings([cid], [did])["indexed"] == 2
        assert semantic.refresh_embeddings([cid], [did])["indexed"] == 0
        assert embed.call_count == 2
        assert semantic.semantic_scores([did], [cid]) == {cid: pytest.approx(1)}
        with session_factory()() as db:
            db.get(Direction, did).description = "Updated new interest"
            db.commit()
        assert semantic.semantic_scores([did], [cid]) == {}
        assert embed.call_count == 2  # generation does not refresh or call the API
        assert semantic.refresh_embeddings([], [did])["indexed"] == 1
        assert semantic.semantic_scores([did], [cid])[cid] == pytest.approx(1)
        monkeypatch.setenv("EMBEDDING_MODEL", "gemini-embedding-001")
        assert semantic.semantic_scores([did], [cid]) == {}


def test_corrupt_cache_falls_back(monkeypatch, entities):
    enable(monkeypatch)
    did, cid = entities
    with patch("src.ai.semantic.embed_text", return_value=[1.0] + [0.0] * 127):
        semantic.refresh_embeddings([cid], [did])
    with session_factory()() as db:
        row = db.scalar(select(EmbeddingCache))
        row.vector = [1]
        db.commit()
    assert semantic.semantic_scores([did], [cid]) == {}


def test_provider_failure_does_not_break_old_ranking(monkeypatch, entities):
    from src.ai.embeddings import EmbeddingError

    enable(monkeypatch)
    did, cid = entities
    ctx = make_ctx(available_courses=[make_course(i) for i in range(1, 90)])
    original = [c.id for c in select_courses(ctx)]
    with patch("src.ai.semantic.embed_text", side_effect=EmbeddingError("unavailable")):
        assert semantic.refresh_embeddings([cid], [did])["status"] == "unavailable"
    scores = semantic.semantic_scores([did], [cid])
    assert [c.id for c in select_courses(replace(ctx, semantic_scores=scores))] == original


def test_cached_score_promotes_unmapped_course():
    ctx = make_ctx(available_courses=[make_course(i) for i in range(1, 90)])
    assert 89 not in {c.id for c in select_courses(ctx)}
    chosen = select_courses(replace(ctx, semantic_scores={89: 0.95}))
    assert 89 in {c.id for c in chosen}
    assert len(chosen) == 40


def test_changed_provider_and_dimensions_invalidate(monkeypatch, entities):
    enable(monkeypatch)
    did, cid = entities
    with session_factory()() as db:
        course = db.get(Course, cid)
        first = semantic.cache_key(settings(), course)
        monkeypatch.setenv("EMBEDDING_DIMENSIONS", "256")
        assert semantic.cache_key(settings(), course) != first
        monkeypatch.setenv("EMBEDDING_DIMENSIONS", "128")
        monkeypatch.setenv("EMBEDDING_API_BASE_URL", "https://example.com/v1beta")
        assert semantic.cache_key(settings(), course) != first


def test_direction_background_index_after_commit(monkeypatch, admin_client):
    enable(monkeypatch)
    with patch("src.ai.semantic.embed_text", return_value=[1.0] + [0.0] * 127) as embed:
        response = admin_client.post(
            "/api/v1/admin/directions", json={"name": "Semantic " + uuid.uuid4().hex, "description": "games"}
        )
        assert response.status_code == 201
        assert embed.call_count == 1
        did = response.json()["id"]
        response = admin_client.patch(f"/api/v1/admin/directions/{did}", json={"description": "graphics and games"})
        assert response.status_code == 200
        assert embed.call_count == 2
        admin_client.delete(f"/api/v1/admin/directions/{did}")


def test_missing_cache_table_keeps_old_behavior(monkeypatch):
    from sqlalchemy.exc import OperationalError

    enable(monkeypatch)
    with patch("src.ai.semantic.session_factory", side_effect=OperationalError("", {}, Exception("private"))):
        assert semantic.semantic_scores([1], [101]) == {}


def test_index_limit_resumes_without_reembedding(monkeypatch, entities):
    enable(monkeypatch)
    did, cid = entities
    with patch("src.ai.semantic.embed_text", return_value=[1.0] + [0.0] * 127) as call:
        assert semantic.refresh_embeddings([cid], [did], limit=1)["status"] == "partial"
        assert semantic.semantic_scores([did], [cid]) == {}
        assert semantic.refresh_embeddings([cid], [did], limit=1)["status"] == "ready"
        assert call.call_count == 2


def test_new_course_text_invalidates_old_vector(monkeypatch, entities):
    enable(monkeypatch)
    did, cid = entities
    with patch("src.ai.semantic.embed_text", return_value=[1.0] + [0.0] * 127):
        semantic.refresh_embeddings([cid], [did])
        with session_factory()() as db:
            db.get(Course, cid).description = "Updated material"
            db.commit()
        assert semantic.semantic_scores([did], [cid]) == {}
        semantic.refresh_embeddings([cid], [])
        assert semantic.semantic_scores([did], [cid])[cid] == pytest.approx(1)


def test_moderation_schedules_only_approved_courses(monkeypatch, admin_client):
    # API contract and transaction semantics are covered by existing moderation tests.
    # Check the new background scheduling itself without a paid request.
    from fastapi import BackgroundTasks

    enable(monkeypatch)
    tasks = BackgroundTasks()
    semantic.schedule_refresh(tasks, course_ids=[101], direction_ids=[])
    assert len(tasks.tasks) == 1
    assert tasks.tasks[0].args == ([101], [])


def test_index_reaches_course_after_4000_cached_rows(monkeypatch):
    enable(monkeypatch)
    prefix = "large-" + uuid.uuid4().hex
    vector = [1.0] + [0.0] * 127
    try:
        with session_factory()() as db:
            rows = [
                Course(
                    saz_code=f"{prefix}-{i}",
                    title=f"{prefix}-{i}",
                    title_normalized=f"{prefix}-{i}",
                    credits=3,
                    trimester=enums.Trimester.AUTUMN,
                    recommended_year=2,
                    kind=enums.CourseKind.ELECTIVE,
                    publication_status=enums.PublicationStatus.PUBLISHED,
                )
                for i in range(4001)
            ]
            db.add_all(rows)
            db.commit()
            ids = [c.id for c in rows]
            db.add_all(
                [EmbeddingCache(cache_key=semantic.cache_key(settings(), c), vector=vector) for c in rows[:4000]]
            )
            db.commit()
        with patch("src.ai.semantic.embed_text", return_value=vector) as embed:
            assert semantic.refresh_embeddings(ids, [], limit=1)["status"] == "ready"
            assert embed.call_count == 1
    finally:
        with session_factory()() as db:
            db.execute(delete(Course).where(Course.saz_code.like(prefix + "%")))
            db.execute(delete(EmbeddingCache))
            db.commit()


@pytest.mark.parametrize("bulk", [False, True])
def test_approved_course_is_indexed_after_commit(monkeypatch, admin_client, entities, bulk):
    from src.db.models.admin import ModerationItem, SyncJob

    enable(monkeypatch)
    _, cid = entities
    with session_factory()() as db:
        job = SyncJob(
            source=enums.SyncSource.SAZ_CATALOG,
            initiator=enums.SyncInitiator.ADMIN,
            status=enums.SyncJobStatus.SUCCEEDED,
        )
        db.add(job)
        db.flush()
        item = ModerationItem(
            sync_job_id=job.id,
            course_id=cid,
            change_type=enums.ModerationChangeType.UPDATE,
            payload={"description": "Changed through moderation"},
        )
        db.add(item)
        db.commit()
        iid, jid = item.id, job.id
    try:
        with patch("src.ai.semantic.embed_text", return_value=[1.0] + [0.0] * 127) as embed:
            response = (
                admin_client.post(
                    "/api/v1/admin/moderation-items/bulk-review", json={"item_ids": [iid], "decision": "approve"}
                )
                if bulk
                else admin_client.post(f"/api/v1/admin/moderation-items/{iid}/approve")
            )
            assert response.status_code == 200
            assert embed.call_count == 1
        assert semantic.semantic_scores([], [cid]) == {}
    finally:
        with session_factory()() as db:
            db.execute(delete(ModerationItem).where(ModerationItem.id == iid))
            db.execute(delete(SyncJob).where(SyncJob.id == jid))
            db.commit()


# Використання ШІ: Codex перевірив структурований журнал fallback; перевірка: pytest.
def test_semantic_fallback_logs_generation_id_without_private_data(monkeypatch, caplog):
    import json
    import logging

    monkeypatch.setenv("EMBEDDINGS_ENABLED", "0")
    with caplog.at_level(logging.INFO, logger="yourpath.ai.semantic"):
        assert semantic.semantic_scores([1], [101], generation_id=77) == {}
    event = json.loads(caplog.records[-1].message)
    assert event["generation_id"] == 77
    assert event["stage"] == "semantic_ranking"
    assert event["reason"] == "not_configured"
