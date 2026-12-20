"""chains.request_id מותר ריק: הזזה רגילה שנשמרה מיד וגררה השלמות של מבחן קודש (FIX69 #354, החלטה 1390)

Revision ID: f69b2c4d6e80
Revises: f53a1d7c2e60
Create Date: 2026-12-20 20:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'f69b2c4d6e80'
down_revision: Union[str, Sequence[str], None] = 'f53a1d7c2e60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column('chains', 'request_id', existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM chains WHERE request_id IS NULL")
    op.alter_column('chains', 'request_id', existing_type=sa.Integer(), nullable=False)
