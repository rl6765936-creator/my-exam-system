"""בדיקת התנגשויות בטופס ולוח עומס צבוע (Issue #150, E3): ספי הצבעים של לוח העומס בטבלת settings

- load.medium_from_percent = 50, load.heavy_from_percent = 200 – הספים של החלטה 5 (ניקוד עומס חלקי מספר
  המשתתפות: מתחת ל-0.5 קל, מתחת ל-2 בינוני, מעל כבד), באחוזים, כדי שאפשר יהיה לכוון אותם בלי פריסה (החלטה 401).

אחורה: שתי ההגדרות יורדות.

Revision ID: e3a7c150d4b2
Revises: d5f9a059e3c1
Create Date: 2026-12-18 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e3a7c150d4b2'
down_revision: Union[str, Sequence[str], None] = 'd5f9a059e3c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"load.medium_from_percent": 50, "load.heavy_from_percent": 200}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
