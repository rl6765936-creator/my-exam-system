"""merge E1 and M2

Revision ID: 9398e50ca925
Revises: d5f9a059e3c1, e7b2c4a91f30
Create Date: 2026-12-18 03:59:13.305634

"""
from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = '9398e50ca925'
down_revision: Union[str, Sequence[str], None] = ('d5f9a059e3c1', 'e7b2c4a91f30')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    """Upgrade schema."""
    pass

def downgrade() -> None:
    """Downgrade schema."""
    pass
