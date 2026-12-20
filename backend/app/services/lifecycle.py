"""מאזינים לאירועים פנימיים, ייבוא הלוח, בוגרות ומשימות מתוזמנות.

משימות 036, 044–048, 078–081, 097.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..clock import today
from ..models import GradReminder, MakeupSlot, SlotStatus
from .makeup import slot_examinees


# ---------------- שינוי שיוך ושינוי בלוח המוסד (078, 079) ----------------
# המאזינים עברו ל-services/auto_sync.py (E7 #156). membership_impact נשאר כאן לתאימות.
from .auto_sync import membership_impact  # noqa: E402,F401


# ---------------- ייבוא הלוח מ-Google Sheets (080, 081) ----------------
# הועבר ל-services/board_import.py (E8, #157). הייבוא כאן רושם את התבנית "board" ואת המאזינים שלה.
from .board_import import BoardTemplate  # noqa: E402,F401


# ---------------- בוגרות (044–047) ----------------
# הועבר ל-services/graduates.py (G1 #164). הייבוא כאן רושם את המאזינים ושומר על תאימות.
from .graduates import (  # noqa: E402,F401
    make_graduates, next_reminder_date, prepare_grad_reminders, remaining_debts, send_grad_reminder,
    suggested_graduates,
)


# ---------------- משימות יומיות ----------------

def mark_past_sessions(db: Session) -> None:
    """מועד שעבר: "התקיים – ממתין לתוצאות", או "הושלם" כשאין בו אף נבחנת משובצת (החלטה 175).
    גם מועד "התקיים" שהתרוקן ולא נסגר (נתונים מלפני החלטה 1330) נסגר כאן – רשת ביטחון, החלטה 1331."""
    from .makeup import set_session_status
    statuses = [SlotStatus.published, SlotStatus.changed, SlotStatus.held]
    for slot in db.query(MakeupSlot).filter(MakeupSlot.status.in_(statuses),
                                            MakeupSlot.date < today()).all():
        set_session_status(db, slot, SlotStatus.held if slot_examinees(db, slot) else SlotStatus.completed, None)


def run_daily(db: Session) -> dict:
    from .events import expire_and_remind
    # צינתוקים: משימות נפרדות voice.plan_tomorrow ו-voice.dispatch (app/tasks.py, services/voice_calls.py, M6)
    res = {"approvals": expire_and_remind(db)}
    mark_past_sessions(db)
    # טופס חסר: משימה נפרדת makeups.missing_forms (app/tasks.py, services/makeup_sessions.py)
    # תזכורת על בקשת זכאות שממתינה: משימה נפרדת makeups.eligibility_reminders (tasks.py, M3)
    # בוגרות
    prepare_grad_reminders(db)
    for rem in db.query(GradReminder).filter(GradReminder.status == "prepared", GradReminder.date <= today()).all():
        send_grad_reminder(db, rem)
    db.commit()
    return res
