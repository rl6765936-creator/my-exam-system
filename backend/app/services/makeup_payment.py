"""תשלום על השלמה במזכירות (החלטה 1690).

כלל עסקי (הבעלים, 21.12): אין סליקת אשראי בסמינר, והתלמידה צריכה להגיע ולשלם למזכירה. השלמה שאושרה
(או שנבחר לה יום בלי צורך באישור) *לא רשומה* עד שהמזכירה מסמנת "שולם". עד אז הסטטוס `approved_unpaid`
("אושרה, ממתינה לתשלום במזכירות"): המקום ביום ההשלמה שמור לה, אבל היא לא ברשימת היום, לא בלוח כרשומה
ולא בצינתוק. אם לא שילמה עד `payment_due_at` – המקום משתחרר אוטומטית והיא חוזרת לבחור יום.

- ההגדרות (טבלת settings): `makeups.payment_required` (דלוק כברירת מחדל) ו-`makeups.payment_due_days` (7).
- נקודת הכניסה היחידה למעבר "שובצה" היא `makeup_placement._place`, והיא קוראת ל-`gate` כאן: כשהתשלום נדרש
  היא מציבה `approved_unpaid` במקום `placed`. כך כל מסלול שמאשר יום (אישור מרכזת, מזכירה בשם המרכזת, בחירה
  מיידית ל"לא עברה" ו"דחייה מאושרת", שיבוץ אוטומטי) עובר אותו שער.
- מעברי הסטטוס עוברים דרך `makeup.set_mr_status` (היסטוריה). אין כאן commit.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..clock import now, today
from ..models import MakeupRequest, MakeupSlot, MRStatus, User
from ..security import bad
from . import app_settings
from .history import record
from .makeup import cancel_calls_for, schedule_call, set_mr_status
from .notify import notify
from .school_calendar import SchoolDays
from .util import fmt_date, fmt_time

REMINDER_DAYS_BEFORE = 2  # תזכורת אחת, יומיים לפני המועד האחרון
RECENT_PAID_DAYS = 14  # כמה זמן "שולם" נשאר מוצג למרכזת ברשימה לקריאה בלבד


_suspended = False


@contextmanager
def suspended() -> Iterator[None]:
    """נתוני הדמו (seed) נבנים כאילו התשלום כבוי: ההשלמות שבהם כבר רשומות, ולא ממתינות לתשלום."""
    global _suspended
    prev, _suspended = _suspended, True
    try:
        yield
    finally:
        _suspended = prev


def required(db: Session | None = None) -> bool:
    return not _suspended and bool(app_settings.get("makeups.payment_required", db))


def due_date(db: Session, slot: MakeupSlot, sd: SchoolDays | None = None) -> date:
    """היום האחרון לשלם: `makeups.payment_due_days` ימים מהיום, אבל לא אחרי היום שלפני יום ההשלמה (אחרת המקום
    היה נשמר לה עד שהיום עבר), ולא לפני היום. המזכירות סגורה בשבת ובחג, ולכן היום האחרון הוא יום לימודים:
    זז אחורה ליום הפתוח הקודם, אבל לא לפני היום (ואם גם היום סגור – ליום הפתוח הבא)."""
    sd = sd or SchoolDays(db)
    t = today()
    d = min(t + timedelta(days=app_settings.get("makeups.payment_due_days", db)), slot.date - timedelta(days=1))
    d = max(d, t)
    while d > t and not sd.is_school_day(d):
        d -= timedelta(days=1)
    return sd.next_school_day(d)


def due_at_for(d: date) -> datetime:
    return datetime.combine(d, time(23, 59, 59))


def gate(db: Session, mr: MakeupRequest, slot: MakeupSlot) -> bool:
    """נקראת מ-`_place` אחרי ששמרו את היום בבקשה: True = התשלום נדרש, והבקשה הופכת ל"אושרה, ממתינה לתשלום"
    (בלי צינתוק ובלי רשימה). False = אין תשלום, ו-`_place` ממשיכה ל"שובצה"."""
    if not required(db):
        return False
    d = due_date(db, slot)
    mr.payment_due_at = due_at_for(d)
    mr.paid_at = mr.paid_by_id = None
    # יומיים או פחות עד המועד האחרון: התזכורת מיותרת (ההודעה על האישור כבר אומרת מתי)
    mr.payment_reminded_at = now() if (d - today()).days <= REMINDER_DAYS_BEFORE else None
    return True


def unpaid_notice(mr: MakeupRequest) -> str:
    assert mr.payment_due_at is not None
    return f"ההשלמה אושרה, ממתינה לתשלום עד {fmt_date(mr.payment_due_at.date())}"


def notify_unpaid(db: Session, mr: MakeupRequest, title_prefix: str | None = None) -> None:
    """הודעה אחת לתלמידה כשהאישור מתקבל: ההשלמה עוד לא רשומה, ואיך להסדיר (קישור למסך ההשלמות)."""
    debt = mr.debt
    assert mr.slot is not None and mr.payment_due_at is not None
    notify(db, debt.student, "makeup_payment_due", f"{unpaid_notice(mr)}: {debt.event.title}",
           body=f"{fmt_date(mr.slot.date)} בשעה {fmt_time(mr.slot.time)}. עד שתשלמי במזכירות ההשלמה לא תירשם",
           link="/me/makeups", ref_type="makeup_request", ref_id=mr.id, channels=("in_app", "email"))


# ---------------- המזכירה ----------------

def _unpaid_query(db: Session):
    return db.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.approved_unpaid)


def unpaid_rows(db: Session) -> list[MakeupRequest]:
    """כל מי שאושרה וטרם שילמה, לפי המועד האחרון (הדחוף ראשון)."""
    return sorted(_unpaid_query(db).all(),
                  key=lambda m: (m.payment_due_at or datetime.max, m.id))


def row(mr: MakeupRequest) -> dict:
    """שורה לרשימת המזכירה ולרשימות המרכזות (לקריאה בלבד). התאריכים כ-ISO, והלקוח מציג עברי."""
    debt = mr.debt
    slot = mr.slot
    due = mr.payment_due_at.date() if mr.payment_due_at else None
    out = {"request_id": mr.id, "student": debt.student.full_name, "student_id": debt.student_id,
           "subject": debt.subject.name if debt.subject else debt.event.title, "exam": debt.event.title,
           "slot_date": slot.date.isoformat() if slot else None, "slot_time": fmt_time(slot.time) if slot else None,
           "due_date": due.isoformat() if due else None,
           "days_left": (due - today()).days if due else None,
           "status": "paid" if mr.status == MRStatus.placed and mr.paid_at else "unpaid",
           "paid_at": mr.paid_at.isoformat() if mr.paid_at else None,
           "can_undo": can_undo(mr)}
    return out


def can_undo(mr: MakeupRequest) -> bool:
    """ביטול "שולם" רק בטעות: באותו יום, ורק כל עוד לא הוזנה תוצאה והיום לא עבר."""
    return (mr.status == MRStatus.placed and mr.paid_at is not None and mr.paid_at.date() == today()
            and mr.slot is not None and mr.slot.date > today())


def _get_for_payment(mr: MakeupRequest | None) -> MakeupRequest:
    if mr is None:
        raise HTTPException(404, "בקשה לא נמצאה")
    return mr


def mark_paid(db: Session, mr: MakeupRequest | None, actor: User) -> MakeupRequest:
    """"שולם": ההשלמה נרשמת. הצינתוק מתוזמן עכשיו (לא לפני), והתלמידה מקבלת הודעה. לחיצה כפולה (כבר שולם)
    היא 409 עם הסבר, לא שגיאה אחרת."""
    mr = _get_for_payment(mr)
    if mr.status != MRStatus.approved_unpaid:
        if mr.status == MRStatus.placed and mr.paid_at is not None:
            raise HTTPException(409, "כבר סומן שהתלמידה שילמה")
        raise HTTPException(409, "ההשלמה הזו לא ממתינה לתשלום")
    if mr.slot is None or mr.slot.date <= today():
        bad("יום ההשלמה כבר הגיע, ואי אפשר לרשום אותה")
    set_mr_status(db, mr, MRStatus.placed, actor, "שולם במזכירות")
    mr.paid_at = now()
    mr.paid_by_id = actor.id
    record(db, "makeup_request", mr.id, "סומן שולם במזכירות", actor=actor,
           new={"paid_at": mr.paid_at, "session_id": mr.slot_id})
    cancel_calls_for(db, mr)
    schedule_call(db, mr)
    debt = mr.debt
    notify(db, debt.student, "makeup_paid", f"ההשלמה ב{debt.event.title} נרשמה",
           body=f"התשלום התקבל במזכירות. {fmt_date(mr.slot.date)} בשעה {fmt_time(mr.slot.time)}",
           link="/me/makeups", ref_type="makeup_request", ref_id=mr.id)
    return mr


def undo_paid(db: Session, mr: MakeupRequest | None, actor: User) -> MakeupRequest:
    """ביטול "שולם" שסומן בטעות, באותו יום בלבד: חוזרת ל"ממתינה לתשלום", בלי צינתוק. אם המועד האחרון כבר חלף
    (סימנו ביום האחרון) – נשאר לה עד סוף היום, כדי שהמשימה לא תשחרר אותה לפני שהמזכירה הספיקה לתקן."""
    mr = _get_for_payment(mr)
    if not can_undo(mr):
        raise HTTPException(409, "אפשר לבטל סימון "
                            "\"שולם\" רק באותו יום, ורק כל עוד לא הוזנה תוצאה")
    set_mr_status(db, mr, MRStatus.approved_unpaid, actor, "סימון \"שולם\" בוטל (נעשה בטעות)")
    old_paid = mr.paid_at
    mr.paid_at = mr.paid_by_id = None
    if mr.payment_due_at is None or mr.payment_due_at < now():
        mr.payment_due_at = due_at_for(today())
    record(db, "makeup_request", mr.id, "בוטל סימון \"שולם\"", actor=actor, old={"paid_at": old_paid},
           new={"paid_at": None})
    cancel_calls_for(db, mr)
    debt = mr.debt
    notify(db, debt.student, "makeup_payment_due", f"ההשלמה ב{debt.event.title} עדיין ממתינה לתשלום",
           body=f"תיקון: התשלום לא נרשם. {unpaid_notice(mr)}", link="/me/makeups",
           ref_type="makeup_request", ref_id=mr.id)
    return mr


# ---------------- משימה יומית: תזכורת ושחרור ----------------

def remind_due_soon(db: Session) -> int:
    """תזכורת אחת, יומיים (`REMINDER_DAYS_BEFORE`) לפני המועד האחרון. אידמפוטנטית: `payment_reminded_at`."""
    n = 0
    for mr in _unpaid_query(db).filter(MakeupRequest.payment_reminded_at.is_(None)).all():
        if mr.payment_due_at is None or mr.slot is None:
            continue
        left = (mr.payment_due_at.date() - today()).days
        if left > REMINDER_DAYS_BEFORE or mr.payment_due_at < now():
            continue
        mr.payment_reminded_at = now()
        debt = mr.debt
        notify(db, debt.student, "makeup_payment_reminder",
               f"תזכורת: ההשלמה ב{debt.event.title} עוד לא שולמה",
               body=f"יש לשלם במזכירות עד {fmt_date(mr.payment_due_at.date())}, ואחרת המקום ישוחרר. "
                    "עד התשלום ההשלמה לא רשומה",
               link="/me/makeups", ref_type="makeup_request", ref_id=mr.id)
        n += 1
    return n


def release_overdue(db: Session) -> int:
    """השלמה שלא שולמה עד `payment_due_at` (או שיום ההשלמה הגיע): המקום משתחרר, והיא חוזרת ל"אפשר לבחור יום"
    (החובה נשארת בתהליך, הזכאות נשמרת). אידמפוטנטית: רק מי שעדיין `approved_unpaid`."""
    n = 0
    for mr in _unpaid_query(db).all():
        overdue = mr.payment_due_at is not None and mr.payment_due_at < now()
        slot_passed = mr.slot is not None and mr.slot.date <= today()
        if not (overdue or slot_passed):
            continue
        slot = mr.slot
        debt = mr.debt
        when = f"{fmt_date(slot.date)} בשעה {fmt_time(slot.time)}" if slot else ""
        set_mr_status(db, mr, MRStatus.awaiting_session_choice, None, "לא שולם עד המועד האחרון")
        mr.slot_id = None
        mr.payment_due_at = None
        mr.placement_approved_by_id = None
        mr.placement_approved_at = None
        record(db, "makeup_request", mr.id, "המקום שוחרר: לא שולם עד המועד האחרון", actor=None,
               old={"session_id": slot.id if slot else None}, new={"session_id": None})
        notify(db, debt.student, "makeup_payment_released", f"המועד שוחרר כי לא שולם בזמן: {debt.event.title}",
               body=f"{when}. אפשר לבחור יום השלמה מחדש" if when else "אפשר לבחור יום השלמה מחדש",
               link="/me/makeups", action_label="לבחירת יום", ref_type="makeup_request", ref_id=mr.id)
        n += 1
    return n


def daily(db: Session) -> dict:
    """המשימה `makeups.payment_deadline`: קודם משחררת מי שהמועד שלה עבר, ואז שולחת תזכורות למי שנשאר."""
    released = release_overdue(db)
    return {"released": released, "reminded": remind_due_soon(db)}


# ---------------- מרכזות: מצב התשלום, לקריאה בלבד ----------------

def status_rows(db: Session, subject_ok) -> list[dict]:
    """אושרו וממתינות לתשלום, ומי ששילמה ב-`RECENT_PAID_DAYS` הימים האחרונים. `subject_ok(mr)` – תחום האחריות."""
    since = now() - timedelta(days=RECENT_PAID_DAYS)
    rows = _unpaid_query(db).all()
    rows += db.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.placed,
                                           MakeupRequest.paid_at.isnot(None), MakeupRequest.paid_at >= since).all()
    rows = [m for m in rows if m.slot is not None and subject_ok(m)]
    rows.sort(key=lambda m: (m.status != MRStatus.approved_unpaid, m.payment_due_at or m.paid_at or datetime.max, m.id))
    return [row(m) for m in rows]
