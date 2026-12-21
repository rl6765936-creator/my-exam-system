"""postpone_requests.details (JSONB) ו-note: פרטים לפי עילה והערה למרכזת (V5, החלטה 1591)

Revision ID: a5d9e2c7b140
Revises: f629b6dd7304
Create Date: 2026-12-21 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = 'a5d9e2c7b140'
down_revision: Union[str, Sequence[str], None] = 'f629b6dd7304'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('postpone_requests', sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('postpone_requests', sa.Column('note', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('postpone_requests', 'note')
    op.drop_column('postpone_requests', 'details')
