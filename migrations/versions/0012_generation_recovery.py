"""Add generation deadline and worker claim.

Використання ШІ: Codex додав міграцію; перевірка: pytest.
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("plan_generations", sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("plan_generations", sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("plan_generations", sa.Column("worker_token", sa.String(36), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        op.execute(sa.text("UPDATE plan_generations SET deadline_at = created_at + interval '300 seconds'"))
    else:
        op.execute(sa.text("UPDATE plan_generations SET deadline_at = datetime(created_at, '+300 seconds')"))
    with op.batch_alter_table("plan_generations") as batch:
        batch.alter_column("deadline_at", nullable=False)


def downgrade():
    with op.batch_alter_table("plan_generations") as batch:
        batch.drop_column("worker_token")
        batch.drop_column("claimed_at")
        batch.drop_column("deadline_at")
