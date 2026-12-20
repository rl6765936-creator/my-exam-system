"""merge C1 and rest days heads (S2)

Revision ID: b51fc74a2bf4
Revises: f1a9d2c7b3e5, c1a6e163b001
Create Date: 2026-12-20 07:58:04.966368

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b51fc74a2bf4'
down_revision: Union[str, Sequence[str], None] = ('f1a9d2c7b3e5', 'c1a6e163b001')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
