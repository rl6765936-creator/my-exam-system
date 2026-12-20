"""approval_requests.typed_by_id: מי הקלידה את הבקשה בשם המבקשת (FIX53 #316, החלטה 1221)

Revision ID: f53a1d7c2e60
Revises: c2b7d4e19a30
Create Date: 2026-12-20 18:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'f53a1d7c2e60'
down_revision: Union[str, Sequence[str], None] = 'c2b7d4e19a30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('approval_requests', sa.Column('typed_by_id', sa.Integer(), nullable=True))
    op.create_foreign_key('approval_requests_typed_by_id_fkey', 'approval_requests', 'users', ['typed_by_id'], ['id'])


def downgrade() -> None:
    op.drop_constraint('approval_requests_typed_by_id_fkey', 'approval_requests', type_='foreignkey')
    op.drop_column('approval_requests', 'typed_by_id')
