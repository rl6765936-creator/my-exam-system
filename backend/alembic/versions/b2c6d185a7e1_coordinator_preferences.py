"""הגדרות אישיות למרכזת ומייל יומי בשעה לכל יום (Issue #185, U2; הצעת האפיון 18.12 §5)

- טבלה חדשה coordinator_preferences: שורה לכל מרכזת ומפתח (services/coordinator_prefs.REGISTRY).
- הגדרה חדשה jobs.daily_time: שעת המשימות היומיות, שעד עכשיו הייתה digest.send_time (החלטה 566).
  היא מקבלת את הערך הנוכחי של digest.send_time, כדי שהמשימות היומיות לא יזוזו.
- digest.send_time: ברירת המחדל משתנה ל-22:00 – רק אם הערך עדיין ברירת המחדל הישנה (07:00), כדי לא לדרוס
  שעה שמזכירת-על קבעה.

אחורה: jobs.daily_time יורדת, digest.send_time חוזרת ל-07:00 (אם היא 22:00), והטבלה יורדת.

Revision ID: b2c6d185a7e1
Revises: e7b2c4a91f30
Create Date: 2026-12-19 10:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b2c6d185a7e1'
down_revision: Union[str, Sequence[str], None] = 'e7b2c4a91f30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_DIGEST, NEW_DIGEST = "07:00", "22:00"
# ברירות המחדל אחרי המיגרציה (נבדק מול REGISTRY ב-tests/test_settings.py): הגדרה חדשה אחת, ואחת שמשתנה
NEW_SETTINGS = {"jobs.daily_time": OLD_DIGEST, "digest.send_time": NEW_DIGEST}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def _get(key: str):
    row = op.get_bind().execute(sa.select(settings_table.c.value).where(settings_table.c.key == key)).first()
    return None if row is None else row[0]


def _set_if(key: str, expected: str, value: str) -> None:
    # JSON בלי אופרטור שוויון ב-PostgreSQL: משווים בפייתון ומעדכנים לפי המפתח
    if _get(key) == expected:
        op.execute(settings_table.update().where(settings_table.c.key == key).values(value=value))


def upgrade() -> None:
    op.create_table(
        'coordinator_preferences',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('key', sa.String(length=100), nullable=False),
        sa.Column('value', sa.JSON(none_as_null=False), nullable=True),
        sa.Column('updated_by_id', sa.Integer(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['updated_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'key'),
    )
    current = _get("digest.send_time")
    op.bulk_insert(settings_table, [{"key": "jobs.daily_time", "value": current or OLD_DIGEST}])
    _set_if("digest.send_time", OLD_DIGEST, NEW_DIGEST)


def downgrade() -> None:
    _set_if("digest.send_time", NEW_DIGEST, OLD_DIGEST)
    op.execute(settings_table.delete().where(settings_table.c.key == "jobs.daily_time"))
    op.drop_table('coordinator_preferences')
