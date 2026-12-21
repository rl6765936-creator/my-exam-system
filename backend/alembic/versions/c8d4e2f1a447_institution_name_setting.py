"""הדפסה ליום ההשלמה (U8, #447): שם המוסד בכותרת המסמכים המודפסים

- settings: `institution.name` = "" – מופיע בראש רשימות הנוכחות והשלטים. ריק = בלי שם מוסד.

אחורה: ההגדרה יורדת.

Revision ID: c8d4e2f1a447
Revises: b5e7c1a9d302
Create Date: 2026-12-21 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c8d4e2f1a447'
down_revision: Union[str, Sequence[str], None] = 'b5e7c1a9d302'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"institution.name": ""}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
