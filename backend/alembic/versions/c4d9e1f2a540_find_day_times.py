"""חיפוש יום מתאים בטופס יצירת מבחן (Issue #409, U4)

- settings: `find_day.morning_time` = "08:30" ו-`find_day.afternoon_time` = "13:00" – שעת ההתחלה
  כשבוחרים "בוקר" או "אחר הצהריים" בחיפוש (החלטה 1543).

אחורה: ההגדרות יורדות.

Revision ID: c4d9e1f2a540
Revises: b6e2d9f41350
Create Date: 2026-12-21 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c4d9e1f2a540'
down_revision: Union[str, Sequence[str], None] = 'b6e2d9f41350'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"find_day.morning_time": "08:30", "find_day.afternoon_time": "13:00"}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
