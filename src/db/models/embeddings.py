# Використання ШІ: Codex додав кеш векторів; перевірка: міграції SQLite/PostgreSQL і pytest.
from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base


class EmbeddingCache(Base):
    """Content-addressed cache; vectors contain no student data or account IDs."""

    __tablename__ = "embedding_cache"
    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    vector: Mapped[list] = mapped_column(JSON, nullable=False)
