"""drop absences and summons settings (decision 20.12.2026, open-questions ט5)

Revision ID: a7c3d9e1f201
Revises: 5f7070069dc8
Create Date: 2026-12-20

"""
from alembic import op

revision = 'a7c3d9e1f201'
down_revision = '5f7070069dc8'
branch_labels = None
depends_on = None

KEYS = ("absences.enabled", "summons.enabled")


def upgrade() -> None:
    op.execute("DELETE FROM settings WHERE key IN ('absences.enabled', 'summons.enabled')")


def downgrade() -> None:
    for k in KEYS:
        op.execute(f"INSERT INTO settings (key, value) VALUES ('{k}', 'false') ON CONFLICT (key) DO NOTHING")
