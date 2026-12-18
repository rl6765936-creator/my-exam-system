"""בקשות אישור על התנגשות (Issue #154, E4): שמות הטבלאות של טכנולוגי §4.1 ו-§4.4, זמני הבקשה והגדרה חדשה

- approval_decisions ← approval_votes, availability ← coordinator_availability, ועמודת המחליפה
  substitute_id ← substitute_user_id (NOT NULL). שמות התכונות בקוד לא השתנו (החלטה 501, כמו החלטה 76).
- approval_requests: reminder_at (מתי התזכורת, חצי מזמן התגובה בשעות של ימי לימודים), closed_at, close_reason.
- ההגדרה approval.school_hours_only = true (F4, החלטה 503).

אחורה: הכול חוזר, וההגדרה יורדת.

Revision ID: e4a1b2c3d154
Revises: d5f9a059e3c1
Create Date: 2026-12-18 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e4a1b2c3d154'
down_revision: Union[str, Sequence[str], None] = 'd5f9a059e3c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"approval.school_hours_only": True}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.rename_table('approval_decisions', 'approval_votes')
    op.rename_table('availability', 'coordinator_availability')
    op.alter_column('coordinator_availability', 'substitute_id', new_column_name='substitute_user_id',
                    existing_type=sa.Integer(), existing_nullable=False, nullable=False)
    op.add_column('approval_requests', sa.Column('reminder_at', sa.DateTime(), nullable=True))
    op.add_column('approval_requests', sa.Column('closed_at', sa.DateTime(), nullable=True))
    op.add_column('approval_requests', sa.Column('close_reason', sa.Text(), nullable=True))
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
    op.drop_column('approval_requests', 'close_reason')
    op.drop_column('approval_requests', 'closed_at')
    op.drop_column('approval_requests', 'reminder_at')
    op.alter_column('coordinator_availability', 'substitute_user_id', new_column_name='substitute_id',
                    existing_type=sa.Integer(), existing_nullable=False)
    op.rename_table('coordinator_availability', 'availability')
    op.rename_table('approval_votes', 'approval_decisions')
