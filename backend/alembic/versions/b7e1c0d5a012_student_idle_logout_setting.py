"""הגדרת ניתוק תלמידה אחרי חוסר פעילות בטבלת settings (משימה 012, אפיון טכנולוגי §3.3 💬)

עד עכשיו הערך היה ב-config.py (STUDENT_IDLE_LOGOUT_MINUTES). זו המלצה שעוד לא אושרה,
ולכן היא עוברת לטבלה ומזכירת-על משנה אותה במסך "הגדרות מערכת".

Revision ID: b7e1c0d5a012
Revises: 9d4c7a20b006
Create Date: 2026-12-17 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7e1c0d5a012'
down_revision: Union[str, Sequence[str], None] = '9d4c7a20b006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"auth.student_idle_logout_minutes": 30}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
