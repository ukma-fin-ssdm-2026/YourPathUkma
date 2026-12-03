# Використання ШІ: Codex перевірив відновлення задач після запуску; перевірка: pytest.
import asyncio
from unittest.mock import Mock

import pytest

from src.api import main


@pytest.mark.parametrize("enabled", [False, True])
def test_recovery_loop_runs_at_start_and_respects_autorun(monkeypatch, enabled):
    expired = Mock(return_value=0)
    pending = Mock(return_value=[42])
    run = Mock()
    monkeypatch.setattr(main, "recover_expired", expired)
    monkeypatch.setattr(main, "unclaimed_generation_ids", pending)
    monkeypatch.setattr(main, "run_generation_task", run)
    monkeypatch.setattr(main.ai, "autorun_enabled", lambda: enabled)
    original_sleep = asyncio.sleep

    async def stop_after_cycle(seconds):
        assert seconds == 15
        await original_sleep(0.05)
        raise asyncio.CancelledError

    monkeypatch.setattr(main.asyncio, "sleep", stop_after_cycle)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main._generation_recovery_loop())
    expired.assert_called_once()
    assert pending.call_count == int(enabled)
    assert run.call_count == int(enabled)


# Використання ШІ: Codex перевірив міграцію дедлайнів; перевірка: pytest.
def test_recovery_migration_backfills_existing_generation_deadlines(tmp_path):
    from datetime import datetime

    from alembic import command
    from sqlalchemy import create_engine, text

    from src.db.migrate import alembic_config

    url = "sqlite:///" + str(tmp_path / "recovery.sqlite")
    config = alembic_config(url)
    command.upgrade(config, "0011")
    engine = create_engine(url)
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO users (id, ms_oid, email, full_name, role, created_at) "
                "VALUES (42, 'test', 'test@example.test', 'Test', 'student', CURRENT_TIMESTAMP)"
            )
        )
        student_id = 42
        db.execute(
            text(
                "INSERT INTO plan_generations (student_id, academic_year, status, attempts, created_at) "
                "VALUES (:student, 2027, 'pending', 0, '2026-01-01 12:00:00')"
            ),
            {"student": student_id},
        )
    command.upgrade(config, "0012")
    with engine.connect() as db:
        deadline = db.scalar(text("SELECT deadline_at FROM plan_generations"))
    assert datetime.fromisoformat(deadline) == datetime(2026, 1, 1, 12, 5)
    command.downgrade(config, "0011")
    command.upgrade(config, "0012")
    command.upgrade(config, "head")
    command.check(config)
    engine.dispose()
