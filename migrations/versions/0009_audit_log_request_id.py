"""Add request_id to audit_log so denied-access records can be tied to server logs (#322).

Використання ШІ: Claude Code додав міграцію #322; перевірка: upgrade/downgrade, pytest.
Колонка nullable без default: наявні рядки append-only журналу не змінюються.
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("audit_log", sa.Column("request_id", sa.String(length=64), nullable=True))


def downgrade():
    op.drop_column("audit_log", "request_id")
