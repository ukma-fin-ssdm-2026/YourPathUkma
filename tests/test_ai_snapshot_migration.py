# Використання ШІ: Codex додав перевірку міграції старих задач; перевірка: pytest.
from alembic import command
from sqlalchemy import create_engine, text

from src.db.migrate import alembic_config


def test_snapshot_migration_preserves_completed_and_fails_pending(tmp_path):
    url = "sqlite:///" + str(tmp_path / "generation-migration.sqlite")
    config = alembic_config(url)
    command.upgrade(config, "0010")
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
                "VALUES (:student, 2027, :status, 0, CURRENT_TIMESTAMP)"
            ),
            [{"student": student_id, "status": "pending"}, {"student": student_id, "status": "succeeded"}],
        )
    command.upgrade(config, "head")
    with engine.connect() as db:
        rows = db.execute(text("SELECT status, error_code, finished_at FROM plan_generations ORDER BY id")).all()
    assert rows[0].status == "failed"
    assert rows[0].error_code == "SNAPSHOT_MISSING"
    assert rows[0].finished_at is not None
    assert rows[1].status == "succeeded"
    assert rows[1].error_code is None
    command.downgrade(config, "0010")
    command.upgrade(config, "head")
    command.check(config)
    engine.dispose()
