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
    # שם המפתח הזר – ברירת המחדל של PostgreSQL (notifications_handled_by_id_fkey), כמו ב-create_all
    op.add_column('notifications', sa.Column(
        'handled_by_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True))


def downgrade() -> None:
    op.drop_column('notifications', 'handled_by_id')
    op.drop_column('notifications', 'handled_at')
