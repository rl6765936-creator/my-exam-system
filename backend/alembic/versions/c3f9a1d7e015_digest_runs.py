"""סיכום יומי למרכזות (משימה 015, אפיון טכנולוגי §4.7, §7.1)

- notifications.delivery: immediate / digest – התראה שנאספת לסיכום היומי במקום מייל מיד.
- digest_runs: סיכום שנשלח למרכזת, שורה אחת למרכזת ליום.

Revision ID: c3f9a1d7e015
Revises: c3a7f1e2d107
Create Date: 2026-12-17 15:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c3f9a1d7e015'
down_revision: Union[str, Sequence[str], None] = 'c3a7f1e2d107'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('notifications', sa.Column(
        'delivery', sa.Enum('immediate', 'digest', name='delivery', native_enum=False, length=40),
        server_default='immediate', nullable=False))
    # התראות קיימות נשארות immediate: הן כבר נכללו בסיכומים של אב הטיפוס, ולא שולחים אותן שוב
    op.create_table(
        'digest_runs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('run_date', sa.Date(), nullable=False),
        sa.Column('sent_at', sa.DateTime(), nullable=False),
        sa.Column('item_count', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'run_date', name='uq_digest_runs_user_date'),
    )
    op.create_index(op.f('ix_digest_runs_user_id'), 'digest_runs', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_digest_runs_user_id'), table_name='digest_runs')
    op.drop_table('digest_runs')
    op.drop_column('notifications', 'delivery')
