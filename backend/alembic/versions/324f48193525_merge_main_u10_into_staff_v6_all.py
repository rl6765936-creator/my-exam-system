"""merge main (U10) into staff v6 all

Revision ID: 324f48193525
Revises: 0b9bab3f2bd2, c7d2e4a1b449
Create Date: 2026-12-21 21:26:06.144407

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '324f48193525'
down_revision: Union[str, Sequence[str], None] = ('0b9bab3f2bd2', 'c7d2e4a1b449')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
