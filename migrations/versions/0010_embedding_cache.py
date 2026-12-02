"""Add optional content-addressed embedding cache.
Використання ШІ: Codex додав міграцію; перевірка: upgrade/downgrade SQLite/PostgreSQL.
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "embedding_cache",
        sa.Column("cache_key", sa.String(64), primary_key=True),
        sa.Column("vector", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("embedding_cache")
