"""שנת סיום לכיתת אם, ושם ייחודי לכל שנת סיום (U11, #452, החלטה 1620)

Revision ID: d4e5ebfd2620
Revises: d4c16a7e5b57
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd4e5ebfd2620'
down_revision: Union[str, Sequence[str], None] = 'd4c16a7e5b57'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # כיתות קיימות נשארות בלי שנת סיום, ואפשר להשלים אותה במסך ניהול הכיתות
    op.add_column('home_classes', sa.Column('graduation_year', sa.Integer(), nullable=True))
    op.drop_constraint(op.f('home_classes_name_key'), 'home_classes', type_='unique')
    op.create_unique_constraint('uq_home_classes_name_year', 'home_classes', ['name', 'graduation_year'],
                                postgresql_nulls_not_distinct=True)


def downgrade() -> None:
    # החזרה תיכשל אם בינתיים נוצרו שתי כיתות באותו שם בשנות סיום שונות – כך לא נמחקים נתונים בשקט
    op.drop_constraint('uq_home_classes_name_year', 'home_classes', type_='unique')
    op.create_unique_constraint(op.f('home_classes_name_key'), 'home_classes', ['name'])
    op.drop_column('home_classes', 'graduation_year')
