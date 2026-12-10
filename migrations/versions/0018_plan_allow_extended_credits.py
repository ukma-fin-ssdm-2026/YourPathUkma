"""Allow a fourth-year plan to use up to 62.5 credits when the deanery permits it.

Використання ШІ: Claude Code додав міграцію прапорця allow_extended_credits.
Перевірка: Alembic (upgrade/downgrade) і pytest.
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "individual_plans",
        sa.Column("allow_extended_credits", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade():
    op.drop_column("individual_plans", "allow_extended_credits")
