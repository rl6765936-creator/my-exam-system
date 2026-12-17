"""טופס אירוע מלא (משימה 059): מבחן חיצוני קבוע במסד, והגדרת סוגים שמותרים ביום שאינו יום לימודים

- אילוץ CHECK בשם ck_events_external_fixed: מבחן חיצוני הוא קבוע, לא ניתן לדחייה, לא מותר להקדים,
  ובלי מקסימום ימי דחייה (עסקי §5.1.3, טכנולוגי §4.3, החלטה 180). לפני האילוץ מתקנים שורות קיימות.
- הגדרה חדשה בטבלת settings: events.non_school_day_types, ריקה (טכנולוגי §5.1, ⏳ החלטה 182).

אחורה: האילוץ וההגדרה יורדים. התיקון של שורות קיימות לא מתבטל (הוא תואם את האפיון).

Revision ID: d5f9a059e3c1
Revises: c3a7f1e2d107
Create Date: 2026-12-17 16:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd5f9a059e3c1'
down_revision: Union[str, Sequence[str], None] = 'c3a7f1e2d107'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EXTERNAL_FIXED_SQL = ("type <> 'external_exam' OR (fixed AND NOT postponable AND NOT allow_advance "
                      "AND max_postpone_days IS NULL)")

# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"events.non_school_day_types": []}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.execute("UPDATE events SET fixed = true, postponable = false, allow_advance = false, "
               "max_postpone_days = NULL WHERE type = 'external_exam'")
    op.create_check_constraint('ck_events_external_fixed', 'events', EXTERNAL_FIXED_SQL)
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
    op.drop_constraint('ck_events_external_fixed', 'events', type_='check')
