"""שבת וחג: המערכת לא פועלת (החלטה 900)

- הגדרות חדשות בטבלת settings: rest.enabled (פעיל), rest.start_time (13:00 בערב שבת וחג),
  rest.end_time (21:00 במוצאי שבת וחג).

אחורה: ההגדרות יורדות.

Revision ID: a600b5ab7e01
Revises: a7c3d9e1f201
Create Date: 2026-12-20 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a600b5ab7e01'
down_revision: Union[str, Sequence[str], None] = 'a7c3d9e1f201'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_SETTINGS = {"rest.enabled": True, "rest.start_time": "13:00", "rest.end_time": "21:00"}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
