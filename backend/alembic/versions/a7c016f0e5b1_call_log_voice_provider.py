"""call_log: recipient, schedule, provider ref, attempts (issue #17, SH-06)

Revision ID: a7c016f0e5b1
Revises: e4d0e309436b
Create Date: 2026-12-16 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7c016f0e5b1'
down_revision: Union[str, Sequence[str], None] = 'e4d0e309436b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('call_log', sa.Column('student_id', sa.Integer(), nullable=True))
    op.add_column('call_log', sa.Column('user_id', sa.Integer(), nullable=True))
    op.add_column('call_log', sa.Column('scheduled_at', sa.DateTime(), nullable=True))
    op.add_column('call_log', sa.Column('provider', sa.String(length=30), nullable=True))
    op.add_column('call_log', sa.Column('provider_ref', sa.String(length=100), nullable=True))
    op.add_column('call_log', sa.Column('attempts', sa.Integer(), nullable=False, server_default='1'))
    op.alter_column('call_log', 'attempts', server_default=None)
    op.add_column('call_log', sa.Column('error', sa.Text(), nullable=True))
    op.add_column('call_log', sa.Column('updated_at', sa.DateTime(), nullable=True))
    op.create_index(op.f('ix_call_log_student_id'), 'call_log', ['student_id'], unique=False)
    op.create_foreign_key('call_log_student_id_fkey', 'call_log', 'students', ['student_id'], ['id'])
    op.create_foreign_key('call_log_user_id_fkey', 'call_log', 'users', ['user_id'], ['id'])


def downgrade() -> None:
    op.drop_constraint('call_log_user_id_fkey', 'call_log', type_='foreignkey')
    op.drop_constraint('call_log_student_id_fkey', 'call_log', type_='foreignkey')
    op.drop_index(op.f('ix_call_log_student_id'), table_name='call_log')
    for col in ('updated_at', 'error', 'attempts', 'provider_ref', 'provider', 'scheduled_at', 'user_id', 'student_id'):
        op.drop_column('call_log', col)
