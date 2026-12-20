"""מאזינים לאירועים פנימיים, ייבוא הלוח, בוגרות ומשימות מתוזמנות.

משימות 036, 044–048, 078–081, 097.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from ..clock import today
from ..config import settings
from . import app_settings
from ..models import (
    Debt, GradReminder,
    GradReminderRecipient, GradStatus, MakeupSlot, SlotStatus,
    Student, StudentStatus, User,
)
from .history import record
from .makeup import OPEN_DEBT, slot_examinees
from .notify import notify, secretaries
from .util import fmt_date


# ---------------- שינוי שיוך ושינוי בלוח המוסד (078, 079) ----------------
# המאזינים עברו ל-services/auto_sync.py (E7 #156). membership_impact נשאר כאן לתאימות.
from .auto_sync import membership_impact  # noqa: E402,F401


# ---------------- ייבוא הלוח מ-Google Sheets (080, 081) ----------------
# הועבר ל-services/board_import.py (E8, #157). הייבוא כאן רושם את התבנית "board" ואת המאזינים שלה.
from .board_import import BoardTemplate  # noqa: E402,F401


# ---------------- בוגרות (044–047) ----------------

def suggested_graduates(db: Session) -> list[Student]:
    """רשימה מוצעת: תלמידות שמסיימות השנה ויש להן חובות פתוחות."""
    from .school_calendar import school_year_bounds
    _, end = school_year_bounds(today())
    out = []
    for s in db.query(Student).filter(Student.status == StudentStatus.active,
                                      Student.graduation_year == end.year).order_by(Student.last_name).all():
        if db.query(Debt).filter(Debt.student_id == s.id, Debt.status.in_(list(OPEN_DEBT))).count():
            out.append(s)
    return out


def make_graduates(db: Session, students: list[Student], actor: User) -> int:
    for s in students:
        if s.status == StudentStatus.graduate:
            continue
        s.status = StudentStatus.graduate
        s.grad_status = GradStatus.no_cert
        s.grad_since = today()
        # החשבון ננעל מיד (ההתחברות נחסמת לפי הסטטוס). שיבוצים פעילים נשארים.
        record(db, "student", s.id, "מעבר לסטטוס בוגרת", actor=actor)
    return len(students)


def remaining_debts(db: Session, student_id: int) -> int:
    return db.query(Debt).filter(Debt.student_id == student_id, Debt.status.in_(list(OPEN_DEBT))).count()


def next_reminder_date(d: date) -> date:
    cands = []
    for y in (d.year, d.year + 1):
        for day, month in app_settings.get("graduates.reminder_dates"):
            cands.append(date(y, month, day))
    return min(c for c in cands if c >= d)


def prepare_grad_reminders(db: Session) -> GradReminder | None:
    """שבוע לפני: הרשימה מגיעה למזכירות, ואפשר להוריד ממנה בוגרות."""
    target = next_reminder_date(today())
    if (target - today()).days > 7:
        return None
    rem = db.query(GradReminder).filter_by(date=target).first()
    if rem:
        return rem
    rem = GradReminder(date=target)
    db.add(rem)
    db.flush()
    for s in db.query(Student).filter(Student.status == StudentStatus.graduate,
                                      Student.grad_status == GradStatus.no_cert,
                                      Student.stop_reminders.is_(False)).all():
        rem.recipients.append(GradReminderRecipient(student_id=s.id))
    for sec in secretaries(db):
        notify(db, sec, "grad_reminder_ready", f"תזכורת חצי-שנתית לבוגרות מוכנה ({len(rem.recipients)} בוגרות)",
               body=f"תישלח ב-{fmt_date(target)}. אפשר להוריד בוגרות מהרשימה", link="/secretary/graduates")
    return rem


def send_grad_reminder(db: Session, rem: GradReminder) -> int:
    n = 0
    for r in rem.recipients:
        if r.removed:
            continue
        x = remaining_debts(db, r.student_id)
        notify(db, r.student, "grad_reminder", "טרם קיבלת תעודה",
               body=f"נותרו לך {x} השלמות. לפרטים פני למזכירות בטלפון {settings.secretary_phone}",
               channels=("email", "call"))
        n += 1
    rem.status = "sent"
    return n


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
