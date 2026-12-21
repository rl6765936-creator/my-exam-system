"""makeup_requests.details (JSONB) ו-note: פרטים לפי עילה והערה למרכזת בבקשת השלמה (החלטה 1680)

Revision ID: c7a3e1b84d26
Revises: a5d9e2c7b140
Create Date: 2026-12-21 15:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = 'c7a3e1b84d26'
down_revision: Union[str, Sequence[str], None] = 'a5d9e2c7b140'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('makeup_requests', sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('makeup_requests', sa.Column('note', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('makeup_requests', 'note')
    op.drop_column('makeup_requests', 'details')
