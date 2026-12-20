"""subjects.active, specializations.active: הורדה מהבחירה (FIX71 #359, החלטה 1431)

Revision ID: f71b3c8d4e10
Revises: a3f8c54e1240
Create Date: 2026-12-20 20:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'f71b3c8d4e10'
down_revision: Union[str, Sequence[str], None] = 'a3f8c54e1240'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('subjects', sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.text('true')))
    op.add_column('specializations', sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.text('true')))


def downgrade() -> None:
    op.drop_column('specializations', 'active')
    op.drop_column('subjects', 'active')
