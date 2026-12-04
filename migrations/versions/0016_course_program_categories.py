"""Separate imported program categories from direction tags.

Використання ШІ: Codex додав відновлення категорій зі схваленого імпорту САЗ.
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("courses", sa.Column("program_categories", sa.JSON(), nullable=True))
    op.add_column("courses", sa.Column("legacy_professional", sa.Boolean(), server_default=sa.false(), nullable=False))
    courses = sa.table(
        "courses",
        sa.column("id"),
        sa.column("program_categories", sa.JSON()),
        sa.column("legacy_professional", sa.Boolean()),
    )
    directions = sa.table("course_directions", sa.column("course_id"))
    items = sa.table(
        "moderation_items",
        sa.column("course_id"),
        sa.column("id"),
        sa.column("reviewed_at"),
        sa.column("status"),
        sa.column("payload", sa.JSON()),
    )
    op.execute(
        courses.update()
        .where(sa.exists(sa.select(1).where(directions.c.course_id == courses.c.id)))
        .values(legacy_professional=True)
    )
    db = op.get_bind()
    if op.get_context().as_sql:
        return
    records = db.execute(
        sa.select(items.c.course_id, items.c.payload)
        .where(
            items.c.course_id.is_not(None),
            sa.cast(items.c.status, sa.String) == "approved",
        )
        .order_by(items.c.reviewed_at.desc().nulls_last(), items.c.id.desc())
    )
    updates = {}
    for course_id, payload in records:
        rules = (payload or {}).get("specialties")
        if isinstance(rules, list) and rules and course_id not in updates:
            updates[course_id] = rules
    if updates:
        db.execute(
            courses.update().where(courses.c.id == sa.bindparam("target_id")),
            [{"target_id": course_id, "program_categories": rules} for course_id, rules in updates.items()],
        )


def downgrade():
    op.drop_column("courses", "legacy_professional")
    op.drop_column("courses", "program_categories")
