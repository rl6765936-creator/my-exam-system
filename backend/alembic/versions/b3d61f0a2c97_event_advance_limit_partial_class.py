"""מקסימום ימי הקדמה ומבחן לחלק מהכיתה (U3, #186; הצעת אפיון 18.12 §2, §6.1)

- events.max_advance_days: כמה ימי לימודים לכל היותר אפשר להקדים (ריק = בלי הגבלה, כשמותר להקדים).
- events.partial_class: מבחן לחלק מהכיתה (קבוצה א' / ב'). ברירת מחדל false.
- האילוץ ck_events_external_fixed: מבחן חיצוני גם בלי מקסימום ימי הקדמה.
אחורה: העמודות נמחקות והאילוץ חוזר לגרסה הקודמת.

Revision ID: b3d61f0a2c97
Revises: b2c6d185a7e1
Create Date: 2026-12-20 01:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'b3d61f0a2c97'
down_revision: Union[str, Sequence[str], None] = 'b2c6d185a7e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_SQL = ("type <> 'external_exam' OR (fixed AND NOT postponable AND NOT allow_advance "
           "AND max_postpone_days IS NULL)")
NEW_SQL = ("type <> 'external_exam' OR (fixed AND NOT postponable AND NOT allow_advance "
           "AND max_postpone_days IS NULL AND max_advance_days IS NULL)")


def upgrade() -> None:
    op.add_column('events', sa.Column('max_advance_days', sa.Integer(), nullable=True))
    op.add_column('events', sa.Column('partial_class', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.drop_constraint('ck_events_external_fixed', 'events', type_='check')
    op.create_check_constraint('ck_events_external_fixed', 'events', NEW_SQL)


def downgrade() -> None:
    op.drop_constraint('ck_events_external_fixed', 'events', type_='check')
    op.create_check_constraint('ck_events_external_fixed', 'events', OLD_SQL)
    op.drop_column('events', 'partial_class')
    op.drop_column('events', 'max_advance_days')
