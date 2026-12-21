"""תשלום על השלמה במזכירות (החלטה 1690)

- makeup_requests.status: ערך חדש approved_unpaid ("אושרה, ממתינה לתשלום במזכירות").
- makeup_requests: payment_due_at (המועד האחרון לשלם), paid_at, paid_by (מי סימנה "שולם"), payment_reminded_at.
- settings: makeups.payment_required = true, makeups.payment_due_days = 7.

אחורה: בקשה שממתינה לתשלום חוזרת ל"שובצה" (כמו שהייתה לפני התשלום), העמודות וההגדרות יורדות והאילוץ חוזר.

Revision ID: d8b4c1a97e52
Revises: c7a3e1b84d26
Create Date: 2026-12-21 18:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'd8b4c1a97e52'
down_revision: Union[str, Sequence[str], None] = 'c7a3e1b84d26'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_STATUSES = ('awaiting_eligibility', 'eligibility_rejected', 'awaiting_session_choice', 'awaiting_exception',
                'awaiting_placement', 'placed', 'passed', 'failed', 'no_show', 'cancelled', 'expired')
NEW_STATUSES = OLD_STATUSES + ('approved_unpaid',)

# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"makeups.payment_required": True, "makeups.payment_due_days": 7}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def _status_check(values: tuple[str, ...]) -> None:
    op.drop_constraint('ck_makeup_requests_status', 'makeup_requests', type_='check')
    op.create_check_constraint('ck_makeup_requests_status', 'makeup_requests',
                               f"status IN ({', '.join(repr(v) for v in values)})")


def upgrade() -> None:
    _status_check(NEW_STATUSES)
    op.add_column('makeup_requests', sa.Column('payment_due_at', sa.DateTime(), nullable=True))
    op.add_column('makeup_requests', sa.Column('paid_at', sa.DateTime(), nullable=True))
    op.add_column('makeup_requests', sa.Column('paid_by', sa.Integer(), nullable=True))
    op.add_column('makeup_requests', sa.Column('payment_reminded_at', sa.DateTime(), nullable=True))
    op.create_foreign_key('makeup_requests_paid_by_fkey', 'makeup_requests', 'users', ['paid_by'], ['id'])
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
    op.execute("UPDATE makeup_requests SET status = 'placed' WHERE status = 'approved_unpaid'")
    _status_check(OLD_STATUSES)
    op.drop_constraint('makeup_requests_paid_by_fkey', 'makeup_requests', type_='foreignkey')
    op.drop_column('makeup_requests', 'payment_reminded_at')
    op.drop_column('makeup_requests', 'paid_by')
    op.drop_column('makeup_requests', 'paid_at')
    op.drop_column('makeup_requests', 'payment_due_at')
