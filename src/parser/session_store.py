"""Persist encrypted account-scoped SAZ cookies.

Використання ШІ: Codex додав сховище з атомарним оновленням. Перевірка: тести сесій і Alembic.
"""

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from ..db.models.saz import SazSession
from ..db.session import session_factory


def read(owner_id: int) -> bytes | None:
    with session_factory()() as db:
        return db.scalar(select(SazSession.encrypted_state).where(SazSession.owner_id == owner_id))


def write(owner_id: int, encrypted_state: bytes, previous: bytes | None = None) -> None:
    with session_factory().begin() as db:
        if previous is not None:
            db.execute(
                update(SazSession)
                .where(SazSession.owner_id == owner_id, SazSession.encrypted_state == previous)
                .values(encrypted_state=encrypted_state)
            )
        else:
            insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgres_insert
            db.execute(
                insert(SazSession)
                .values(owner_id=owner_id, encrypted_state=encrypted_state)
                .on_conflict_do_update(index_elements=[SazSession.owner_id], set_={"encrypted_state": encrypted_state})
            )


def clear(owner_id: int) -> None:
    with session_factory().begin() as db:
        db.execute(delete(SazSession).where(SazSession.owner_id == owner_id))
