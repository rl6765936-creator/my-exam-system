"""בוגרות: מעבר מרוכז, פרטי קשר, תזכורת חצי-שנתית ותעודה (G1 #164, עסקי §7.1.9, §7.2.5).

מצבי בוגרת (UML §10.6): ללא תעודה ← ממתינה לתעודה ← קיבלה תעודה.
- כל החובות נסגרו (או בוטלו): "ממתינה לתעודה" אוטומטית, והתראה למזכירות (מאזין ל-DutyClosed).
- נפתחה חובה חדשה לבוגרת שממתינה לתעודה: חזרה ל"ללא תעודה" (מאזין ל-DutyCreated, החלטה 1403).
- המזכירה מסמנת "קיבלה תעודה" רק כשאין חובות פתוחות.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from ..clock import today
from ..config import settings
from ..models import (
    Debt, GradReminder, GradReminderRecipient, GradStatus, MakeupRequest, MRStatus, Student, StudentStatus, User,
)
from . import app_settings, bus
from .history import changed_fields, record
from .makeup import OPEN_DEBT
from .notify import notify, secretaries
from .util import fmt_date, plural_he


def remaining_debts(db: Session, student_id: int) -> int:
    return db.query(Debt).filter(Debt.student_id == student_id, Debt.status.in_(list(OPEN_DEBT))).count()


# ---------------- מעבר מרוכז (044) ----------------

def suggested_graduates(db: Session) -> list[Student]:
    """רשימה מוצעת: תלמידות שמסיימות השנה ויש להן חובות פתוחות."""
    from .school_calendar import school_year_bounds
    _, end = school_year_bounds(today())
    out = []
    for s in db.query(Student).filter(Student.status == StudentStatus.active,
                                      Student.graduation_year == end.year).order_by(Student.last_name).all():
        if remaining_debts(db, s.id):
            out.append(s)
    return out


def _wait_for_certificate_if_done(db: Session, st: Student, actor: User | None) -> bool:
    """בוגרת "ללא תעודה" שאין לה חובות פתוחות: עוברת ל"ממתינה לתעודה", והמזכירות מקבלות התראה (עסקי §7.1.9 #5)."""
    if st.status != StudentStatus.graduate or st.grad_status != GradStatus.no_cert:
        return False
    if remaining_debts(db, st.id):
        return False
    st.grad_status = GradStatus.waiting_cert
    record(db, "student", st.id, "ממתינה לתעודה", actor=actor,
           old={"grad_status": GradStatus.no_cert}, new={"grad_status": GradStatus.waiting_cert})
    for s in secretaries(db):
        notify(db, s, "grad_done", f"כל החובות של {st.full_name} נסגרו – ממתינה לתעודה", link="/secretary/graduates")
    return True


def make_graduates(db: Session, students: list[Student], actor: User) -> int:
    """מעבר מרוכז לסטטוס בוגרת. מחזירה כמה עברו בפועל (מי שכבר בוגרת מדולגת, החלטה 1401).

    היא יוצאת מרשימות הנבחנות של מבחנים ואירועים עתידיים, כמו עזיבת קבוצה (בקשות דחייה ממתינות מתבטלות; ט120, החלטה 1408).
    החשבון ננעל מיד (ההתחברות נחסמת לפי הסטטוס). שיבוצים פעילים נשארים, ומעכשיו כל הודעה עליהם יוצאת בכל
    הערוצים (notify). לשיבוץ עתידי מתוכנן גם צינתוק יום לפני, כמו לכל בוגרת ששובצה (עסקי §7.2.5 #2–3, החלטה 1402).
    """
    from .voice_calls import schedule_call
    n = 0
    for s in students:
        if s.status != StudentStatus.active:
            continue
        s.status = StudentStatus.graduate
        s.grad_status = GradStatus.no_cert
        s.grad_since = today()
        record(db, "student", s.id, "מעבר לסטטוס בוגרת", actor=actor,
               old={"status": StudentStatus.active}, new={"status": StudentStatus.graduate})
        n += 1
        db.flush()
        # יוצאת מרשימות הנבחנות של המבחנים והאירועים העתידיים, כמו עזיבת קבוצה (ט120, החלטה 1408)
        left = sorted({("home_class", s.home_class_id)} - {("home_class", None)} |
                      {("specialization", sp.id) for sp in s.specializations} | {("institution", None)}, key=str)
        bus.publish(db, bus.GroupMembershipChanged(student=s, joined=[], left=left, actor=actor, graduated=True))
        # בלי חובות פתוחות (למשל החובה האחרונה נסגרה בין הצגת הרשימה לאישור): ישר ל"ממתינה לתעודה" (החלטה 1400)
        _wait_for_certificate_if_done(db, s, actor)
        placed = (db.query(MakeupRequest).join(Debt, MakeupRequest.debt_id == Debt.id)
                  .filter(Debt.student_id == s.id, MakeupRequest.status == MRStatus.placed).all())
        for mr in placed:
            schedule_call(db, mr)
    return n


def update_contact(db: Session, st: Student, fields: dict, actor: User) -> None:
    """עריכת טלפון, מייל והפסקת תזכורות של בוגרת (עסקי §7.1.9 #2). רק השדות שנשלחו; כל שינוי בהיסטוריה."""
    keys = ("phone", "email", "stop_reminders")
    old = {k: getattr(st, k) for k in keys}
    for k in keys:
        if k not in fields:
            continue
        v = fields[k]
        if isinstance(v, str):
            v = v.strip() or None
        if k == "stop_reminders":
            v = bool(v)
        setattr(st, k, v)
    o, nw = changed_fields(old, {k: getattr(st, k) for k in keys})
    if nw:
        record(db, "student", st.id, "עריכת פרטי בוגרת", actor=actor, old=o, new=nw)


# ---------------- תעודה (047) ----------------

def give_certificate(db: Session, st: Student, actor: User) -> None:
    from ..security import bad
    if st.status != StudentStatus.graduate or st.grad_status != GradStatus.waiting_cert:
        bad("הבוגרת לא ממתינה לתעודה")
    if remaining_debts(db, st.id):
        bad("לבוגרת יש עדיין חובות פתוחות")
    st.grad_status = GradStatus.got_cert
    st.grad_cert_date = today()
    record(db, "student", st.id, "קיבלה תעודה", actor=actor,
           old={"grad_status": GradStatus.waiting_cert}, new={"grad_status": GradStatus.got_cert})


@bus.subscribe(bus.DutyClosed)
def _on_duty_closed(db: Session, ev: bus.DutyClosed) -> None:
    _wait_for_certificate_if_done(db, ev.debt.student, ev.actor)


@bus.subscribe(bus.DutyCreated)
def _on_duty_created(db: Session, ev: bus.DutyCreated) -> None:
    """חובה חדשה לבוגרת שממתינה לתעודה (למשל תיקון נוכחות במבחן ישן): חזרה ל"ללא תעודה" (החלטה 1403)."""
    st = ev.debt.student
    if st.status != StudentStatus.graduate or st.grad_status != GradStatus.waiting_cert:
        return
    st.grad_status = GradStatus.no_cert
    record(db, "student", st.id, "חזרה ל\"ללא תעודה\": נפתחה חובה חדשה", actor=ev.actor,
           old={"grad_status": GradStatus.waiting_cert}, new={"grad_status": GradStatus.no_cert})


# ---------------- תזכורת חצי-שנתית (046) ----------------

def next_reminder_date(d: date) -> date:
    cands = []
    for y in (d.year, d.year + 1):
        for day, month in app_settings.get("graduates.reminder_dates"):
            cands.append(date(y, month, day))
    return min(c for c in cands if c >= d)


def _should_remind(st: Student) -> bool:
    return st.status == StudentStatus.graduate and st.grad_status == GradStatus.no_cert and not st.stop_reminders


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
        notify(db, sec, "grad_reminder_ready", f"תזכורת חצי-שנתית לבוגרות מוכנה ({plural_he(len(rem.recipients), 'בוגרת אחת', 'בוגרות')})",
               body=f"תישלח ב-{fmt_date(target)}. אפשר להוריד בוגרות מהרשימה", link="/secretary/graduates")
    return rem


def send_grad_reminder(db: Session, rem: GradReminder) -> int:
    """שליחה בכל הערוצים. התנאים נבדקים שוב בשליחה: מי שסיימה, קיבלה תעודה או ביקשה להפסיק אחרי ההכנה – מדולגת
    (החלטה 1404)."""
    n = 0
    for r in rem.recipients:
        if r.removed or not _should_remind(r.student):
            continue
        x = remaining_debts(db, r.student_id)
        notify(db, r.student, "grad_reminder", "טרם קיבלת תעודה",
               body=f"{plural_he(x, 'נותרה לך השלמה אחת', f'נותרו לך {x} השלמות')}. לפרטים פני למזכירות בטלפון {settings.secretary_phone}",
               channels=tuple(rem.channels or ("email", "call")))
        n += 1
    rem.status = "sent"
    return n


def run_semiannual(db: Session) -> dict:
    """המשימה `graduates.semiannual` (טכנולוגי §6): שבוע לפני התאריך – הרשימה למזכירות; בתאריך ואחריו – שליחה.
    אידמפוטנטית: תזכורת אחת לכל תאריך, ותזכורת שנשלחה לא נשלחת שוב."""
    prepared = prepare_grad_reminders(db)
    sent = 0
    for rem in db.query(GradReminder).filter(GradReminder.status == "prepared", GradReminder.date <= today()).all():
        sent += send_grad_reminder(db, rem)
    return {"prepared": prepared.id if prepared is not None and prepared.status == "prepared" else None, "sent": sent}


def toggle_recipient(db: Session, x: GradReminderRecipient, actor: User) -> None:
    """הורדה או החזרה של בוגרת לתזכורת שעוד לא נשלחה, עם היסטוריה (החלטה 1405)."""
    from ..security import bad
    rem = db.get(GradReminder, x.reminder_id)
    if rem is None or rem.status != "prepared":
        bad("התזכורת כבר נשלחה")
    x.removed = not x.removed
    x.removed_by_id = actor.id if x.removed else None
    action = "הוסרה מהתזכורת החצי-שנתית" if x.removed else "הוחזרה לתזכורת החצי-שנתית"
    record(db, "student", x.student_id, f"{action} ({fmt_date(rem.date)})", actor=actor)
