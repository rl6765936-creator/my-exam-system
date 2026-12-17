"""אינדקס events(date, status) למנוע ההתנגשויות (Issue #146 E2; טכנולוגי §5.2, החלטה 236)

האינדקס השני ש-§5.2 מבקש, event_participants(student_id), כבר קיים.

Revision ID: e2c1a5d7f146
Revises: d2a8f022c1e5
Create Date: 2026-12-17 20:00:00

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'e2c1a5d7f146'
down_revision: Union[str, Sequence[str], None] = 'd2a8f022c1e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index('ix_events_date_status', 'events', ['date', 'status'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_events_date_status', table_name='events')
