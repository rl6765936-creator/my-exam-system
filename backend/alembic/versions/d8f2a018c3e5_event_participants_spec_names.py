"""רשימת משתתפות באירוע (משימה 018): שמות העמודות לפי אפיון טכנולוגי §4.3

- how -> origin, excluded -> manually_excluded.
- origin הוא enum: group / manual (עם אילוץ CHECK). מי שנכנסה כי הצטרפה לקבוצה אחרי היצירה
  (הערך הישן auto_join) נחשבת group (החלטה 161).

אחורה: השמות הישנים חוזרים והאילוץ יורד. הערך auto_join לא משוחזר (נשאר group), וזה בטוח:
הקוד הישן מבדיל רק בין manual לכל השאר.

Revision ID: d8f2a018c3e5
Revises: d8a4c2e6f015
Create Date: 2026-12-17 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd8f2a018c3e5'
down_revision: Union[str, Sequence[str], None] = 'd8a4c2e6f015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE event_participants SET how = 'group' WHERE how IS NULL OR how NOT IN ('group', 'manual')")
    op.alter_column('event_participants', 'how', new_column_name='origin',
                    existing_type=sa.String(length=20), type_=sa.String(length=40), existing_nullable=False)
    op.alter_column('event_participants', 'excluded', new_column_name='manually_excluded',
                    existing_type=sa.Boolean(), existing_nullable=False)
    op.create_check_constraint('ck_event_participants_origin', 'event_participants', "origin IN ('group', 'manual')")


def downgrade() -> None:
    op.drop_constraint('ck_event_participants_origin', 'event_participants', type_='check')
    op.alter_column('event_participants', 'manually_excluded', new_column_name='excluded',
                    existing_type=sa.Boolean(), existing_nullable=False)
    op.alter_column('event_participants', 'origin', new_column_name='how',
                    existing_type=sa.String(length=40), type_=sa.String(length=20), existing_nullable=False)
