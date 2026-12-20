"""צינתוק במוצאי שבת: שעה אחרי צאת השבת (Issue #290, FIX37, החלטה 1107)

- settings: `voice.after_rest_delay_minutes` = 60 – צינתוק שנדחה בגלל שבת או חג יוצא כך וכך דקות אחרי
  `rest.end_time` (ההחלטה של רות: "במוצאי שבת שעה אחרי צאת שבת").

אחורה: ההגדרה יורדת.

Revision ID: e1107a5c0d42
Revises: f36c0a1d2e60
Create Date: 2026-12-20 23:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e1107a5c0d42'
down_revision: Union[str, Sequence[str], None] = 'f36c0a1d2e60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"voice.after_rest_delay_minutes": 60}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
