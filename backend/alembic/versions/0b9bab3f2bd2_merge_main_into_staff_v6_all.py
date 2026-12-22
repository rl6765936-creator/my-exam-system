"""merge main into staff v6 all

Revision ID: 0b9bab3f2bd2
Revises: d4e5ebfd2620, e7f1a2b3c4d5
Create Date: 2026-12-21 19:54:06.103779

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0b9bab3f2bd2'
down_revision: Union[str, Sequence[str], None] = ('d4e5ebfd2620', 'e7f1a2b3c4d5')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
