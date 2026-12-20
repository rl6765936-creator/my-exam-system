"""מי שלחה בפועל את בקשת האישור (#260, החלטה 1060)

approval_requests: sent_actor_id (בשם מי נשלחה) ו-sent_typed_by_id (מי הקלידה). ריקות = המבקשת שלחה בעצמה,
וכך גם בבקשות קיימות.

Revision ID: a260c7e4d1b9
Revises: c2b7d4e19a30
Create Date: 2026-12-20 15:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a260c7e4d1b9'
down_revision: Union[str, Sequence[str], None] = 'c2b7d4e19a30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = ('sent_actor_id', 'sent_typed_by_id')


def upgrade() -> None:
    for col in COLUMNS:
        op.add_column('approval_requests', sa.Column(col, sa.Integer(), sa.ForeignKey('users.id'), nullable=True))


def downgrade() -> None:
    for col in reversed(COLUMNS):
        op.drop_column('approval_requests', col)  # המפתח הזר נמחק עם העמודה
