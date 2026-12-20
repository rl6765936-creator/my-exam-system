"""merge heads for S3 base

Revision ID: da53ef973edc
Revises: b51fc74a2bf4, f1a9d2c7b3e5
Create Date: 2026-12-20 08:07:31.855378

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'da53ef973edc'
down_revision: Union[str, Sequence[str], None] = ('b51fc74a2bf4', 'f1a9d2c7b3e5')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
