"""סטטוס "טופל" להתראות, נפרד מ"נקראה" (משימה 015, החלטה 144)

Revision ID: d8a4c2e6f015
Revises: c3f9a1d7e015
Create Date: 2026-12-17 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd8a4c2e6f015'
down_revision: Union[str, Sequence[str], None] = 'c3f9a1d7e015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('notifications', sa.Column('handled_at', sa.DateTime(), nullable=True))
    op.add_column('notifications', sa.Column('handled_by_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_notifications_handled_by_id_users', 'notifications', 'users',
                          ['handled_by_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint('fk_notifications_handled_by_id_users', 'notifications', type_='foreignkey')
    op.drop_column('notifications', 'handled_by_id')
    op.drop_column('notifications', 'handled_at')
