"""Track explicitly saved plans.

Використання ШІ: Codex додав міграцію зі збереженням видимості наявних планів (#293).
Перевірка — Alembic і pytest.
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("individual_plans", sa.Column("is_saved", sa.Boolean(), server_default=sa.true(), nullable=False))


def downgrade():
    op.drop_column("individual_plans", "is_saved")
