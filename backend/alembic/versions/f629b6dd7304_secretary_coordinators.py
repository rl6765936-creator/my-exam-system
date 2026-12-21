"""שיוך מזכירות למרכזות (Issue #412, U5)

- טבלה חדשה `secretary_coordinators` (רבים-לרבים): מזכירה פועלת בשם מרכזת רק אם היא משויכת אליה.
- כדי שמסד קיים ימשיך לעבוד כמו היום, כל מזכירה קיימת משויכת לכל מרכזת קיימת (חוץ מעצמה).
  אחר כך כל מרכזת (או תפקיד-על) מסירה ומוסיפה במסך ההגדרות (החלטה 1561).

אחורה: הטבלה יורדת, וחוזרים ל"כל המזכירות שוות".

Revision ID: f629b6dd7304
Revises: c4d9e1f2a540
Create Date: 2026-12-21 13:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f629b6dd7304'
down_revision: Union[str, Sequence[str], None] = 'c4d9e1f2a540'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('secretary_coordinators',
    sa.Column('secretary_id', sa.Integer(), nullable=False),
    sa.Column('coordinator_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['coordinator_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['secretary_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('secretary_id', 'coordinator_id')
    )
    op.create_index(op.f('ix_secretary_coordinators_coordinator_id'), 'secretary_coordinators', ['coordinator_id'], unique=False)
    # המצב הקיים נשמר: כל מזכירה פעילה משויכת לכל מרכזת פעילה
    op.execute("""
        INSERT INTO secretary_coordinators (secretary_id, coordinator_id)
        SELECT s.id, c.id FROM users s, users c
        WHERE s.active AND c.active AND s.id <> c.id
          AND s.roles::jsonb ? 'secretary' AND c.roles::jsonb ? 'coordinator'
    """)


def downgrade() -> None:
    op.drop_index(op.f('ix_secretary_coordinators_coordinator_id'), table_name='secretary_coordinators')
    op.drop_table('secretary_coordinators')
