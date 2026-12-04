"""Persist parse diagnostics and expiry for the deanery workflow.

Використання ШІ: Codex додав міграцію #290.
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("normative_course_entries", sa.Column("weekly_hours", sa.Numeric(4, 1), nullable=True))
    op.add_column("deanery_plan_documents", sa.Column("parse_rows", sa.JSON(), nullable=True))
    op.add_column("deanery_plan_documents", sa.Column("parse_deadline", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("normative_course_entries", "weekly_hours")
    op.drop_column("deanery_plan_documents", "parse_deadline")
    op.drop_column("deanery_plan_documents", "parse_rows")
