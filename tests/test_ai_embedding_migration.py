# Використання ШІ: Codex додав round-trip міграції кешу; перевірка pytest.
from alembic import command
from sqlalchemy import create_engine, inspect, text

from src.db.migrate import alembic_config


def test_embedding_cache_migration_roundtrip(tmp_path):
    url = "sqlite:///" + str(tmp_path / "embedding-migration.sqlite")
    config = alembic_config(url)
    command.upgrade(config, "0009")
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO directions (id,name,name_normalized,description) "
                "VALUES (1,'Preserve','preserve','original')"
            )
        )
    command.upgrade(config, "head")
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO embedding_cache (cache_key,vector) VALUES ('key','[1,0]')"))
    command.downgrade(config, "0009")
    assert "embedding_cache" not in inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT name FROM directions WHERE id=1")) == "Preserve"
    command.upgrade(config, "head")
    assert "embedding_cache" in inspect(engine).get_table_names()
    command.check(config)
    engine.dispose()
