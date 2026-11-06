"""performance indexes

These indexes used to be created at application startup by
``main.create_performance_indexes``. They are declared on the models now and
carried here, so a production database (RUN_STARTUP_BOOTSTRAP=false) gets them
through ``alembic upgrade head``.

Revision ID: b1f2c3d4e5f6
Revises: a26a16ee2240
Create Date: 2026-11-06
"""
from typing import Sequence, Union

from alembic import op


revision: str = "b1f2c3d4e5f6"
down_revision: Union[str, None] = "a26a16ee2240"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


INDEXES = [
    ("idx_master_joint_category", "structure_master_joint_list", ["inspection_category"]),
    (
        "idx_structure_master_joint_project_draw",
        "structure_master_joint_list",
        ["project_id", "draw_no"],
    ),
    ("idx_final_date", "structure_final_inspection", ["final_date"]),
    (
        "idx_structure_final_project_date",
        "structure_final_inspection",
        ["project_id", "final_date"],
    ),
    ("idx_structure_final_result", "structure_final_inspection", ["final_result"]),
    (
        "idx_structure_ndt_status_project_method",
        "structure_ndt_status_records",
        ["project_id", "ndt_type"],
    ),
]


def upgrade() -> None:
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns, unique=False)


def downgrade() -> None:
    for name, table, _columns in reversed(INDEXES):
        op.drop_index(name, table_name=table)
