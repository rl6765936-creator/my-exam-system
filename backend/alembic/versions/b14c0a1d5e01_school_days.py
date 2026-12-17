"""ימי לימודים: הטבלה המחושבת school_days (משימה 014, אפיון טכנולוגי §4.2, §5.1)

כל יום לימודים (לא שבת ולא בטבלה institution_days) עם ordinal עולה, בחלון שמשנת הלימודים
הקודמת עד הבאה, ומורחב לכל יום שבלוח. המילוי כאן הוא תמונה ראשונית; מכאן והלאה הטבלה נבנית מחדש
בקוד (`services/school_calendar.rebuild_school_days`) בכל שינוי בלוח ופעם ביום.

Revision ID: b14c0a1d5e01
Revises: 9d4c7a20b006
Create Date: 2026-12-17 10:00:00

"""
from datetime import date, timedelta
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b14c0a1d5e01'
down_revision: Union[str, Sequence[str], None] = '9d4c7a20b006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

START_MONTH = 9  # שנת הלימודים מתחילה בספטמבר (settings.school_year_start_month)


def _year_start(d: date) -> date:
    return date(d.year if d.month >= START_MONTH else d.year - 1, START_MONTH, 1)


def upgrade() -> None:
    table = op.create_table(
        'school_days',
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('ordinal', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('date'),
        sa.UniqueConstraint('ordinal'),
    )
    bind = op.get_bind()
    off = {r[0] for r in bind.execute(sa.text("SELECT date FROM institution_days"))}
    this_year = _year_start(date.today())
    start = date(this_year.year - 1, START_MONTH, 1)
    end = date(this_year.year + 2, START_MONTH, 1) - timedelta(days=1)
    if off:
        start = min(start, _year_start(min(off)))
        end = max(end, date(_year_start(max(off)).year + 1, START_MONTH, 1) - timedelta(days=1))
    rows = []
    cur = start
    while cur <= end:
        if cur.weekday() != 5 and cur not in off:
            rows.append({'date': cur, 'ordinal': len(rows) + 1})
        cur += timedelta(days=1)
    if rows:
        op.bulk_insert(table, rows)


def downgrade() -> None:
    op.drop_table('school_days')
