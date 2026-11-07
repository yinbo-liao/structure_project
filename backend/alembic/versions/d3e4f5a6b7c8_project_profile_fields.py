"""add builder/client/class profile fields to projects

Revision ID: d3e4f5a6b7c8
Revises: c2d3e4f5a6b7
Create Date: 2026-11-07

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d3e4f5a6b7c8"
down_revision: Union[str, None] = "c2d3e4f5a6b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.add_column(sa.Column("builder_name", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("builder_logo", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("client_name", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("client_logo", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("project_class", sa.String(length=100), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.drop_column("project_class")
        batch_op.drop_column("client_logo")
        batch_op.drop_column("client_name")
        batch_op.drop_column("builder_logo")
        batch_op.drop_column("builder_name")
