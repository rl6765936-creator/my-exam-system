"""תשובות המרכזות 20.12 (Issue #289, FIX36): מבחן ביום שישי רק במקרה חריג

- settings: `events.exam_exceptional_weekdays` = ["fri"] – ימים שבהם קביעה או הזזה של מבחן היא "מקרה חריג"
  ודורשת אישור מפורש (ח3, החלטה 1060).

אחורה: ההגדרה יורדת.

Revision ID: f36c0a1d2e60
Revises: c2b7d4e19a30
Create Date: 2026-12-20 20:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f36c0a1d2e60'
down_revision: Union[str, Sequence[str], None] = 'c2b7d4e19a30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"events.exam_exceptional_weekdays": ["fri"]}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
