"""בקשות אישור על התנגשות (Issue #154, E4): שמות הטבלאות של טכנולוגי §4.1 ו-§4.4, זמני הבקשה והגדרה חדשה

- approval_decisions ← approval_votes, availability ← coordinator_availability, ועמודת המחליפה
  substitute_id ← substitute_user_id (NOT NULL). שמות התכונות בקוד לא השתנו (החלטה 501, כמו החלטה 76).
- approval_requests: reminder_at (מתי התזכורת, חצי מזמן התגובה בשעות של ימי לימודים), closed_at, close_reason.
- ההגדרה approval.school_hours_only = true (F4, החלטה 503).
- approval.urgent_if_days_before: ברירת המחדל משתנה מ-3 ל-2 ("המבחן בעוד יומיים או פחות", הצעת האפיון 18.12
  §3) – רק אם הערך עדיין 3, כדי לא לדרוס ערך שמזכירת-על קבעה (החלטה 504).

אחורה: הכול חוזר, ההגדרה החדשה יורדת, ו-approval.urgent_if_days_before חוזרת ל-3 (אם היא 2).

Revision ID: e4a1b2c3d154
Revises: b2c6d185a7e1
Create Date: 2026-12-18 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e4a1b2c3d154'
down_revision: Union[str, Sequence[str], None] = 'b2c6d185a7e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"approval.school_hours_only": True, "approval.urgent_if_days_before": 2}
OLD_URGENT_DAYS = 3

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def _get(key: str):
    row = op.get_bind().execute(sa.select(settings_table.c.value).where(settings_table.c.key == key)).first()
    return None if row is None else row[0]


def _set_if(key: str, expected, value) -> None:
    # JSON בלי אופרטור שוויון ב-PostgreSQL: משווים בפייתון ומעדכנים לפי המפתח
    if _get(key) == expected:
        op.execute(settings_table.update().where(settings_table.c.key == key).values(value=value))


def upgrade() -> None:
    op.rename_table('approval_decisions', 'approval_votes')
    op.rename_table('availability', 'coordinator_availability')
    op.alter_column('coordinator_availability', 'substitute_id', new_column_name='substitute_user_id',
                    existing_type=sa.Integer(), existing_nullable=False, nullable=False)
    op.add_column('approval_requests', sa.Column('reminder_at', sa.DateTime(), nullable=True))
    op.add_column('approval_requests', sa.Column('closed_at', sa.DateTime(), nullable=True))
    op.add_column('approval_requests', sa.Column('close_reason', sa.Text(), nullable=True))
    op.bulk_insert(settings_table, [{"key": "approval.school_hours_only", "value": True}])
    _set_if("approval.urgent_if_days_before", OLD_URGENT_DAYS, 2)


def downgrade() -> None:
    _set_if("approval.urgent_if_days_before", 2, OLD_URGENT_DAYS)
    op.execute(settings_table.delete().where(settings_table.c.key == "approval.school_hours_only"))
    op.drop_column('approval_requests', 'close_reason')
    op.drop_column('approval_requests', 'closed_at')
    op.drop_column('approval_requests', 'reminder_at')
    op.alter_column('coordinator_availability', 'substitute_user_id', new_column_name='substitute_id',
                    existing_type=sa.Integer(), existing_nullable=False)
    op.rename_table('coordinator_availability', 'availability')
    op.rename_table('approval_votes', 'approval_decisions')
