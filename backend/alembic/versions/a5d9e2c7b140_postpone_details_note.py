"""postpone_requests.details (JSONB) ו-note: פרטים לפי עילה והערה למרכזת (V5, החלטה 1592). וגם: בהגדרה postponement.reasons השמורה "אירוע משפחתי" ← "שמחה משפחתית" (במקומה), ונוספת העילה "שני מבחנים באותו יום"

Revision ID: a5d9e2c7b140
Revises: f629b6dd7304
Create Date: 2026-12-21 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = 'a5d9e2c7b140'
down_revision: Union[str, Sequence[str], None] = 'f629b6dd7304'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))
OLD_LABEL = "אירוע משפחתי"
NEW_LABEL = "שמחה משפחתית"


def _swap(old: str, new: str) -> None:
    """מחליפה את תווית העילה ברשימה השמורה בהגדרות (במקומה, רק אם הרשימה קיימת ועוד לא עודכנה)."""
    row = op.get_bind().execute(sa.select(settings_table.c.value).where(settings_table.c.key == "postponement.reasons")).first()
    reasons = None if row is None else row[0]
    if isinstance(reasons, list) and old in reasons and new not in reasons:
        op.execute(settings_table.update().where(settings_table.c.key == "postponement.reasons")
                   .values(value=[new if r == old else r for r in reasons]))


SAME_DAY = "שני מבחנים באותו יום"
SEMINARY = "צרכי הסמינר"
OTHER = "אחר"


# הערך אחרי המיגרציה על מסד חדש (בדיקת ההתאמה לרישום ב-tests/test_settings.py); על מסד קיים היא מעדכנת את הרשימה השמורה
NEW_SETTINGS = {"postponement.reasons": ["מחלה", NEW_LABEL, "התנגשות עם מבחן אחר", SAME_DAY, SEMINARY, OTHER]}


def _put(reasons: list) -> None:
    op.execute(settings_table.update().where(settings_table.c.key == "postponement.reasons").values(value=reasons))


def _reasons():
    row = op.get_bind().execute(sa.select(settings_table.c.value).where(settings_table.c.key == "postponement.reasons")).first()
    return None if row is None else row[0]


def _add_same_day() -> None:
    """מוסיפה את העילה החדשה לרשימה השמורה: לפני "צרכי הסמינר", ואחרת לפני "אחר", ואחרת בסוף. רק אם עוד אין אותה."""
    reasons = _reasons()
    if isinstance(reasons, list) and SAME_DAY not in reasons:
        at = next((reasons.index(x) for x in (SEMINARY, OTHER) if x in reasons), len(reasons))
        _put(reasons[:at] + [SAME_DAY] + reasons[at:])


def upgrade() -> None:
    _swap(OLD_LABEL, NEW_LABEL)
    _add_same_day()
    op.add_column('postpone_requests', sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('postpone_requests', sa.Column('note', sa.Text(), nullable=True))


def downgrade() -> None:
    reasons = _reasons()
    if isinstance(reasons, list) and SAME_DAY in reasons:
        _put([r for r in reasons if r != SAME_DAY])
    _swap(NEW_LABEL, OLD_LABEL)
    op.drop_column('postpone_requests', 'note')
    op.drop_column('postpone_requests', 'details')
