"""ראיתי של תלמידה על הודעת מרכזת (V5)

Revision ID: b5e7c1a9d302
Revises: f629b6dd7304
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b5e7c1a9d302'
down_revision: Union[str, Sequence[str], None] = 'f629b6dd7304'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('student_message_acks',
    sa.Column('student_id', sa.Integer(), nullable=False),
    sa.Column('coordinator_id', sa.Integer(), nullable=False),
    sa.Column('text_hash', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['coordinator_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['student_id'], ['students.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('student_id', 'coordinator_id')
    )


def downgrade() -> None:
    op.drop_table('student_message_acks')
