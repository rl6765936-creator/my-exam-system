"""U16 (#457): הגדרות מוסד – שם הסמינר וטלפון המזכירות

- settings: `institution.name` = "" (שם הסמינר; ריק = בלי שם, כמו היום)
- settings: `institution.secretary_phone` = "" (ריק = הטלפון מהגדרות השרת, כמו היום). החלטה 1670.

אחורה: ההגדרות יורדות.

Revision ID: d4c16a7e5b57
Revises: b5e7c1a9d302
Create Date: 2026-12-21 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd4c16a7e5b57'
down_revision: Union[str, Sequence[str], None] = 'b5e7c1a9d302'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"institution.name": "", "institution.secretary_phone": ""}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
