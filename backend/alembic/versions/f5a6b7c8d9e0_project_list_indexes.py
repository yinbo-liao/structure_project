"""add (project_id, id) indexes for stable server-side pagination

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-12-29

"""
from typing import Sequence, Union

from alembic import op


revision: str = "f5a6b7c8d9e0"
down_revision: Union[str, None] = "e4f5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEXES = [
    ("idx_structure_master_joint_project_id_id", "structure_master_joint_list"),
    ("idx_structure_material_project_id_id", "structure_material_register"),
    ("idx_structure_fitup_project_id_id", "structure_fitup_inspection"),
    ("idx_structure_final_project_id_id", "structure_final_inspection"),
    ("idx_structure_ndt_request_project_id_id", "structure_ndt_requests"),
    ("idx_structure_ndt_status_project_id_id", "structure_ndt_status_records"),
    ("idx_ndt_tests_project_id_id", "ndt_tests"),
    ("idx_wps_register_project_id_id", "wps_register"),
    ("idx_welder_register_project_id_id", "welder_register"),
]


def upgrade() -> None:
    for name, table in INDEXES:
        op.create_index(name, table, ["project_id", "id"], unique=False)


def downgrade() -> None:
    for name, table in reversed(INDEXES):
        op.drop_index(name, table_name=table)
