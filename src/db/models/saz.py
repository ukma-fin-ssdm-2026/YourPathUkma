"""Encrypted SAZ login state for one application account.

Використання ШІ: Codex додав модель персональної сесії. Перевірка: Alembic і тести САЗ.
"""

from sqlalchemy import ForeignKey, LargeBinary
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, BigIntId


class SazSession(Base):
    __tablename__ = "saz_sessions"

    owner_id: Mapped[int] = mapped_column(BigIntId, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    encrypted_state: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
