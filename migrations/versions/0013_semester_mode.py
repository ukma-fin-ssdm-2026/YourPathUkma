"""Зберігає підтверджене модератором правило для багатосеместрових курсів.

Використання ШІ: Codex створив міграцію; перевірка: upgrade/downgrade і pytest.
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("courses", sa.Column("semester_mode", sa.String(16), nullable=False, server_default="unknown"))
    with op.batch_alter_table("plan_items") as batch:
        batch.drop_constraint("uq_plan_items_plan_id_course_id", type_="unique")
        batch.create_unique_constraint(
            "uq_plan_items_plan_id_course_id_trimester", ["plan_id", "course_id", "trimester"]
        )
    with op.batch_alter_table("academic_records") as batch:
        batch.drop_constraint("uq_academic_records_student_id_course_id", type_="unique")
        batch.create_unique_constraint(
            "uq_record_offering",
            ["student_id", "course_id", "trimester"],
        )


def downgrade():
    with op.batch_alter_table("academic_records") as batch:
        batch.drop_constraint("uq_record_offering", type_="unique")
        batch.create_unique_constraint("uq_academic_records_student_id_course_id", ["student_id", "course_id"])
    with op.batch_alter_table("plan_items") as batch:
        batch.drop_constraint("uq_plan_items_plan_id_course_id_trimester", type_="unique")
        batch.create_unique_constraint("uq_plan_items_plan_id_course_id", ["plan_id", "course_id"])
    op.drop_column("courses", "semester_mode")
