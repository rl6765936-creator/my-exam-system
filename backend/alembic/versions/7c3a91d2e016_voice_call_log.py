"""ספק שיחות: רישום מלא של כל שיחה ב-call_log (משימה 016)

למי (student_id), מתי (scheduled_at), איזה ספק ומזהה אצלו, מספר ניסיונות, שגיאה ועדכון אחרון.

Revision ID: 7c3a91d2e016
Revises: e4d0e309436b
Create Date: 2026-12-16 21:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '7c3a91d2e016'
down_revision: Union[str, Sequence[str], None] = 'e4d0e309436b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('call_log', sa.Column('student_id', sa.Integer(), nullable=True))
    op.add_column('call_log', sa.Column('scheduled_at', sa.DateTime(), nullable=True))
    op.add_column('call_log', sa.Column('provider', sa.String(length=30), nullable=True))
    op.add_column('call_log', sa.Column('provider_ref', sa.String(length=100), nullable=True))
    op.add_column('call_log', sa.Column('attempts', sa.Integer(), nullable=False, server_default='1'))
    op.add_column('call_log', sa.Column('error', sa.String(length=500), nullable=True))
    op.add_column('call_log', sa.Column('updated_at', sa.DateTime(), nullable=True))
    op.alter_column('call_log', 'attempts', server_default=None)
    op.create_foreign_key('call_log_student_id_fkey', 'call_log', 'students', ['student_id'], ['id'],
                          ondelete='SET NULL')
    op.create_index('ix_call_log_student_id', 'call_log', ['student_id'])
    # שיחות ישנות נרשמו רק בספק הדמה, וכולן "יצאו"
    op.execute("UPDATE call_log SET provider = 'dummy', scheduled_at = created_at WHERE provider IS NULL")


def downgrade() -> None:
    op.drop_index('ix_call_log_student_id', table_name='call_log')
    op.drop_constraint('call_log_student_id_fkey', 'call_log', type_='foreignkey')
    op.drop_column('call_log', 'updated_at')
    op.drop_column('call_log', 'error')
    op.drop_column('call_log', 'attempts')
    op.drop_column('call_log', 'provider_ref')
    op.drop_column('call_log', 'provider')
    op.drop_column('call_log', 'scheduled_at')
    op.drop_column('call_log', 'student_id')
