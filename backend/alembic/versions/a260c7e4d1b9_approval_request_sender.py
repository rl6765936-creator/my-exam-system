"""בשם מי נשלחה בפועל בקשת האישור (#260, החלטה 1580)

approval_requests.sent_actor_id: בשם מי נשלחה הבקשה, כשזו לא המבקשת (בעלת האירוע) – שותפה לקודש או מרכזת
שהמקצוע הועבר אליה. ריקה = המבקשת שלחה בעצמה, וכך גם בבקשות קיימות. מי שהקלידה – בעמודה הקיימת typed_by_id.

Revision ID: a260c7e4d1b9
Revises: c4d9e1f2a540
Create Date: 2026-12-21 10:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a260c7e4d1b9'
down_revision: Union[str, Sequence[str], None] = 'c4d9e1f2a540'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('approval_requests',
                  sa.Column('sent_actor_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True))


def downgrade() -> None:
    op.drop_column('approval_requests', 'sent_actor_id')  # המפתח הזר נמחק עם העמודה
