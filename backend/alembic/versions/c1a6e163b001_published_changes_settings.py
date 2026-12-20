"""שינויים באירוע שפורסם (Issue #163, C1): ארבע הגדרות חדשות בטבלת settings

- changes.call_on_advance: הקדמת מבחן – הודעה במערכת וגם צינתוק (החלטה 760).
- changes.cancel_approved_postponement_duties: ביטול או הזזה מבטלים חובות "דחייה מאושרת" (F7, החלטה 761).
- changes.auto_move_makeup: מבחן שזז ליום השלמה שתלמידה משובצת אליו – היא עוברת ליום אחר (החלטה 762).
- changes.late_trip_alert: טיול שנקבע אחרי שמבחנים שובצו – התראה למרכזות, בלי הזזה אוטומטית (החלטה 765).

אין שינוי במבנה הטבלאות: שינוי תאריך, ביטול ושינוי רשימה נשענים על הטבלאות הקיימות.
אחורה: ארבע ההגדרות יורדות.

Revision ID: c1a6e163b001
Revises: 5f7070069dc8
Create Date: 2026-12-20 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c1a6e163b001'
down_revision: Union[str, Sequence[str], None] = '5f7070069dc8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_SETTINGS = {"changes.call_on_advance": True, "changes.cancel_approved_postponement_duties": True,
                "changes.auto_move_makeup": True, "changes.late_trip_alert": True}
KEYS = list(NEW_SETTINGS)

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.bulk_insert(settings_table, [{"key": k, "value": True} for k in KEYS])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(KEYS)))
