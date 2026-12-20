"""בקשת השלמה בשלב אחד: יום וסיבה, אישור מרכזת ושיבוץ (Issue #153, M4; הצעת האפיון 18.12 §4, §6.3)

- makeup_requests: עמודות request_reason (הסיבה שהתלמידה בחרה או כתבה) ו-see_me_at ("תגשי אליי").
- makeup_requests.status: ערך חדש expired (פגה – המרכזת לא אישרה עד יום ההשלמה).
- slot_change_requests.new_session_id: היום החדש בבקשת החלפה (החלפה מאושרת על ידי המרכזת).
- נתונים: אין יותר אישור שיבוץ של המזכירות ואין חריגה למבחן שלישי (החלטות 311, 313). awaiting_placement
  עובר ל-placed, awaiting_exception חוזר ל"ממתינה לאישור המרכזת", ובקשות חריגה פתוחות מתבטלות.

אחורה: expired חוזר ל-cancelled, העמודות יורדות והאילוץ חוזר. השיבוצים שהומרו לא חוזרים לסטטוס הישן
(אין דרך לדעת מי הייתה ממתינה לאישור מזכירה), וזה תקין גם במכונת המצבים הישנה.

Revision ID: c4d9e1f7a2b3
Revises: e4a1b2c3d154
Create Date: 2026-12-20 10:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c4d9e1f7a2b3'
down_revision: Union[str, Sequence[str], None] = 'e4a1b2c3d154'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_STATUSES = ('awaiting_eligibility', 'eligibility_rejected', 'awaiting_session_choice', 'awaiting_exception',
                'awaiting_placement', 'placed', 'passed', 'failed', 'no_show', 'cancelled')
NEW_STATUSES = OLD_STATUSES + ('expired',)


def _status_check(values: tuple[str, ...]) -> None:
    op.drop_constraint('ck_makeup_requests_status', 'makeup_requests', type_='check')
    op.create_check_constraint('ck_makeup_requests_status', 'makeup_requests',
                               f"status IN ({', '.join(repr(v) for v in values)})")


def upgrade() -> None:
    op.add_column('makeup_requests', sa.Column('request_reason', sa.Text(), nullable=True))
    op.add_column('makeup_requests', sa.Column('see_me_at', sa.DateTime(), nullable=True))
    op.add_column('slot_change_requests', sa.Column('new_session_id', sa.Integer(), nullable=True))
    op.create_foreign_key('slot_change_requests_new_session_id_fkey', 'slot_change_requests', 'makeup_sessions',
                          ['new_session_id'], ['id'])
    _status_check(NEW_STATUSES)
    op.execute("UPDATE makeup_requests SET status = 'placed' WHERE status = 'awaiting_placement'")
    op.execute("UPDATE makeup_requests SET status = 'awaiting_eligibility' WHERE status = 'awaiting_exception'")
    op.execute("UPDATE exceptions SET status = 'cancelled' WHERE status = 'pending'")


def downgrade() -> None:
    op.execute("UPDATE makeup_requests SET status = 'cancelled' WHERE status = 'expired'")
    _status_check(OLD_STATUSES)
    op.drop_constraint('slot_change_requests_new_session_id_fkey', 'slot_change_requests', type_='foreignkey')
    op.drop_column('slot_change_requests', 'new_session_id')
    op.drop_column('makeup_requests', 'see_me_at')
    op.drop_column('makeup_requests', 'request_reason')
