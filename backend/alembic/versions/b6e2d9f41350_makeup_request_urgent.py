"""בקשת השלמה דחופה מאושרת עד יום ההשלמה עצמו (FIX65, #348; החלטה 1351)

- makeup_requests.urgent: הבקשה הוגשה (או שהיום שלה הוחלף) כשנשארו פחות מ-`makeups.urgent_school_days` ימי
  לימודים עד יום ההשלמה. בקשה כזו לא פגה יום לפני ההשלמה אלא ביום ההשלמה עצמו (ט110, ט31).
  בקשות קיימות מקבלות false, כלומר ממשיכות לפי הכלל הרגיל (פגות יום לפני).

אחורה: העמודה יורדת.

Revision ID: b6e2d9f41350
Revises: f71b3c8d4e10
Create Date: 2026-12-20 21:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b6e2d9f41350'
down_revision: Union[str, Sequence[str], None] = 'f71b3c8d4e10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('makeup_requests', sa.Column('urgent', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('makeup_requests', 'urgent')
