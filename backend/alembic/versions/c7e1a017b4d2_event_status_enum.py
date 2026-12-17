"""אירוע בסיסי (משימה 017): סטטוסים ומקור של אירוע לפי אפיון טכנולוגי §4.3

- הסטטוס "pending" נקרא עכשיו "pending_approval", כמו ב-§4.3. שורות קיימות מתעדכנות, וגם ערכי
  הסטטוס בהיסטוריה של אירועים (audit_log.old / audit_log.new), כדי שיוצגו נכון.
- המקור (source) הוא enum: manual / import. העמודה מתרחבת ל-40 תווים, כמו כל עמודות ה-enum.
- אילוצי CHECK על הסטטוס ועל המקור: אי אפשר לשמור ערך שאינו ברשימה.

אחורה: הכול חוזר, כולל "pending" בשורות ובהיסטוריה.

Revision ID: c7e1a017b4d2
Revises: b14c0a1d5e01
Create Date: 2026-12-17 10:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c7e1a017b4d2'
down_revision: Union[str, Sequence[str], None] = 'b14c0a1d5e01'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STATUSES = ('draft', 'pending_approval', 'published', 'rejected', 'expired', 'cancelled')
SOURCES = ('manual', 'import')


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _rename_status_in_history(old: str, new: str) -> None:
    for col in ('old', 'new'):
        op.execute(sa.text(
            f"UPDATE audit_log SET {col} = jsonb_set({col}::jsonb, '{{status}}', to_jsonb(CAST(:new AS text)))::json "
            f"WHERE entity = 'event' AND {col} IS NOT NULL AND json_typeof({col}) = 'object' "
            f"AND {col}->>'status' = :old"
        ).bindparams(old=old, new=new))


def upgrade() -> None:
    op.execute("UPDATE events SET status = 'pending_approval' WHERE status = 'pending'")
    _rename_status_in_history('pending', 'pending_approval')
    op.alter_column('events', 'source', existing_type=sa.String(length=20), type_=sa.String(length=40),
                    existing_nullable=False)
    op.create_check_constraint('ck_events_status', 'events', _in('status', STATUSES))
    op.create_check_constraint('ck_events_source', 'events', _in('source', SOURCES))


def downgrade() -> None:
    op.drop_constraint('ck_events_source', 'events', type_='check')
    op.drop_constraint('ck_events_status', 'events', type_='check')
    op.alter_column('events', 'source', existing_type=sa.String(length=40), type_=sa.String(length=20),
                    existing_nullable=False)
    _rename_status_in_history('pending_approval', 'pending')
    op.execute("UPDATE events SET status = 'pending' WHERE status = 'pending_approval'")
