"""clashes.import_id: מאיזה ייבוא של לוח המבחנים נוצרה ההתנגשות (Issue #157 E8; עסקי §5.1.7.4, F12, החלטה 558)

Revision ID: e8b157c0a1d2
Revises: e7b2c4a91f30
Create Date: 2026-12-18 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'e8b157c0a1d2'
down_revision: Union[str, Sequence[str], None] = 'e7b2c4a91f30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('clashes', sa.Column('import_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_clashes_import_id'), 'clashes', ['import_id'], unique=False)
    op.create_foreign_key('clashes_import_id_fkey', 'clashes', 'imports', ['import_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint('clashes_import_id_fkey', 'clashes', type_='foreignkey')
    op.drop_index(op.f('ix_clashes_import_id'), table_name='clashes')
    op.drop_column('clashes', 'import_id')
