"""תשובות המרכזות לטופס השני (FIX54, #318; החלטה 1240)

- makeup_requests.note_visible_to_student: המרכזת בוחרת שהתלמידה תראה את הערת הדחייה (ט29).
- settings:
  - postponement.urgent_days: 3 ← 2 ("כשנשארו פחות מיומיים", ט743). רק אם הערך עדיין 3.
  - postponement.reasons: נוספת "צרכי הסמינר" לפני "אחר" (ט742, ט30). רק אם היא עוד לא ברשימה.
  - מפתחות חדשים: makeups.urgent_school_days (ט32), makeups.expire_school_days_before (ט31),
    changes.late_trip_alert_days_after (ט74).

אחורה: העמודה והמפתחות החדשים יורדים, הסף חוזר ל-3 (אם הוא 2), ו"צרכי הסמינר" יוצאת מהרשימה.

Revision ID: a3f8c54e1240
Revises: f53a1d7c2e60
Create Date: 2026-12-20 20:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a3f8c54e1240'
down_revision: Union[str, Sequence[str], None] = 'f53a1d7c2e60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))

SEMINARY = "צרכי הסמינר"
OTHER = "אחר"
ADDED = {"makeups.urgent_school_days": 2, "makeups.expire_school_days_before": 1,
         "changes.late_trip_alert_days_after": 1}
# הערכים החדשים (בדיקת ההתאמה לרישום ב-tests/test_settings.py)
NEW_SETTINGS = {**ADDED, "postponement.urgent_days": 2,
                "postponement.reasons": ["מחלה", "אירוע משפחתי", "התנגשות עם מבחן אחר", SEMINARY, OTHER]}


def _get(key: str):
    row = op.get_bind().execute(sa.select(settings_table.c.value).where(settings_table.c.key == key)).first()
    return None if row is None else row[0]


def _put(key: str, value) -> None:
    op.execute(settings_table.update().where(settings_table.c.key == key).values(value=value))


def upgrade() -> None:
    op.add_column('makeup_requests', sa.Column('note_visible_to_student', sa.Boolean(), nullable=False,
                                               server_default=sa.false()))
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in ADDED.items()])
    if _get("postponement.urgent_days") == 3:  # ערך שתפקיד-על קבעה לא נדרס
        _put("postponement.urgent_days", 2)
    reasons = _get("postponement.reasons")
    if isinstance(reasons, list) and SEMINARY not in reasons:
        at = reasons.index(OTHER) if OTHER in reasons else len(reasons)
        _put("postponement.reasons", reasons[:at] + [SEMINARY] + reasons[at:])


def downgrade() -> None:
    reasons = _get("postponement.reasons")
    if isinstance(reasons, list) and SEMINARY in reasons:
        _put("postponement.reasons", [r for r in reasons if r != SEMINARY])
    if _get("postponement.urgent_days") == 2:
        _put("postponement.urgent_days", 3)
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(ADDED))))
    op.drop_column('makeup_requests', 'note_visible_to_student')
