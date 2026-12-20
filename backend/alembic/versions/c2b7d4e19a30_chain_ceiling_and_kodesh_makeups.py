"""שרשרת החלפות (Issue #166, C2): תקרת שרשרת של 3 מבחנים, והשלמות קודש בשרשרת

- settings: `chain.max_swaps` נספרת עכשיו במבחנים (כולל הראשון), וברירת המחדל עולה מ-2 ל-3 (הצעת האפיון 18.12
  §6.4; ⏳ ט3, החלטה 780). שורה ששינו ידנית (ערך אחר מ-2) נשארת כמו שהיא.
- chains.kodesh_makeups: תלמידות שמבחן הקודש שלהן נופל ביום שאליו מבחן בשרשרת זז, ועוברות להשלמה של מבחן
  הקודש (מבחני קודש לא זזים; החלטה 784). עמודה אופציונלית, JSON.

אחורה: העמודה יורדת, ותקרת השרשרת חוזרת ל-2 אם היא עדיין 3.

Revision ID: c2b7d4e19a30
Revises: c1a6e163b001
Create Date: 2026-12-20 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c2b7d4e19a30'
down_revision: Union[str, Sequence[str], None] = 'c1a6e163b001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))
KEY = "chain.max_swaps"
NEW_SETTINGS = {KEY: 3}  # הערך החדש (בדיקת ההתאמה לרישום ב-tests/test_settings.py)


def _set(old: int, new: int) -> None:
    # עמודת value היא JSON: משווים לטקסט של ה-JSON, כדי שגם ערך שנשמר כמספר וגם כטקסט ייתפסו
    op.execute(settings_table.update()
               .where(settings_table.c.key == KEY, sa.cast(settings_table.c.value, sa.Text) == str(old))
               .values(value=new))


def upgrade() -> None:
    op.add_column('chains', sa.Column('kodesh_makeups', sa.JSON(), nullable=True))
    _set(2, 3)


def downgrade() -> None:
    _set(3, 2)
    op.drop_column('chains', 'kodesh_makeups')
