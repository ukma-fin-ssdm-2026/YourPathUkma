"""Persist generation preference snapshots.

Використання ШІ: Codex додав міграцію; перевірка: pytest на SQLite.
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("plan_generations", sa.Column("preferences_snapshot", sa.JSON(), nullable=True))
    op.execute(
        sa.text(
            "UPDATE plan_generations SET status = 'failed', error_code = 'SNAPSHOT_MISSING', "
            "error_message = 'Побажання не збережено. Повторіть запуск генерації.', "
            "finished_at = CURRENT_TIMESTAMP WHERE status = 'pending'"
        )
    )


def downgrade():
    op.drop_column("plan_generations", "preferences_snapshot")
