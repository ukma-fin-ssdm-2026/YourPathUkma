"""Store the faculty from approved SAZ catalog data.

Використання ШІ: Codex додав перенесення факультетів із модерації.
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("courses", sa.Column("faculty", sa.String(300), nullable=True))
    courses = sa.table("courses", sa.column("id"), sa.column("faculty", sa.String(300)))
    items = sa.table(
        "moderation_items",
        sa.column("id"),
        sa.column("course_id"),
        sa.column("status"),
        sa.column("reviewed_at"),
        sa.column("payload", sa.JSON()),
    )
    name = sa.func.trim(items.c.payload["faculty"].as_string())
    latest = (
        sa.select(name)
        .where(
            items.c.course_id == courses.c.id,
            sa.cast(items.c.status, sa.String) == "approved",
            sa.func.length(name).between(1, 300),
        )
        .order_by(items.c.reviewed_at.desc().nulls_last(), items.c.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    op.execute(courses.update().values(faculty=latest))
    op.create_index("ix_courses_faculty", "courses", ["faculty"])


def downgrade():
    op.drop_index("ix_courses_faculty", table_name="courses")
    op.drop_column("courses", "faculty")
