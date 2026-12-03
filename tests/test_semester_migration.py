"""Використання ШІ: Codex додав регресію міграції; перевірка: pytest."""

from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from src.db.migrate import alembic_config
from src.db.seed import seed_demo_data


def test_migration_preserves_existing_course_and_plan(tmp_path):
    url = "sqlite:///" + str(tmp_path / "semester.sqlite")
    config = alembic_config(url)
    command.upgrade(config, "head")
    engine = create_engine(url)
    with Session(engine) as db:
        seed_demo_data(db)
        db.commit()
    command.downgrade(config, "0012")
    with engine.connect() as db:
        before = db.execute(text("SELECT id, course_id, trimester FROM plan_items ORDER BY id")).all()
    command.upgrade(config, "head")
    with engine.connect() as db:
        assert db.execute(text("SELECT id, course_id, trimester FROM plan_items ORDER BY id")).all() == before
        assert db.scalar(text("SELECT semester_mode FROM courses WHERE id = 101")) == "unknown"
    command.check(config)
    engine.dispose()
