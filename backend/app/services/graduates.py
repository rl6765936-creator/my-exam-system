"""בוגרות (G1, #164): מעבר מרוכז, פרטי קשר, תזכורת חצי-שנתית ותעודה.

אפיון עסקי §7.1.9, §7.2.5; טכנולוגי §4.6, §6; UML §10.6 (מצבי בוגרת).

מצבי הבוגרת (UML §10.6) עוברים רק דרך set_grad_status, כמו חובה ובקשה ב-services/makeup.py:
    (תלמידה פעילה) ← בוגרת – ללא תעודה      מעבר מרוכז בסוף שנה, רק עם חובות פתוחות (make_graduates)
    ללא תעודה ← ממתינה לתעודה                   כל החובות נסגרו, אוטומטית (מאזין ל-DutyClosed)
    ממתינה לתעודה ← קיבלה תעודה                 המזכירה מסמנת (mark_certificate)
מעבר אחר זורק InvalidMakeupTransition (409 ב-API) לפני שמשהו נכתב.

הקוד עבר לכאן מ-services/lifecycle.py ומ-services/makeup.py (אב הטיפוס, משימות 044–047). בוגרת לא מתחברת:
ההתחברות נחסמת לפי הסטטוס (security.py), וכל הודעה אליה יוצאת בכל הערוצים (services/notify.py).
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from ..clock import today
from ..config import settings
from ..models import (
    ACTIVE_MR, OPEN_DEBT, Debt, GradReminder, GradReminderRecipient, GradStatus, InvalidMakeupTransition,
    MakeupRequest, MakeupSlot, MRStatus, Student, StudentStatus, User,
)
from ..security import bad
from . import app_settings, bus
from .history import record
from .notify import notify, secretaries
from .util import GRAD_STATUS_LABEL, fmt_date

# מכונת המצבים של בוגרת (UML §10.6). None = תלמידה פעילה שעוד לא עברה לבוגרת.
# ממתינה לתעודה ← ללא תעודה: לא בתרשים. תיקון תוצאת השלמה ש"עברה" בטעות פותח מחדש את החובה
# (makeup_results.correct, M5, החלטה 710), ולכן הבוגרת שוב לא סגרה את כל החובות (החלטה 646).
GRAD_TRANSITIONS: dict[GradStatus | None, frozenset[GradStatus]] = {
    None: frozenset({GradStatus.no_cert}),
    GradStatus.no_cert: frozenset({GradStatus.waiting_cert}),
    GradStatus.waiting_cert: frozenset({GradStatus.got_cert, GradStatus.no_cert}),
    GradStatus.got_cert: frozenset(),
}


def set_grad_status(db: Session, st: Student, new: GradStatus, actor: User | None,
                    reason: str | None = None, action: str | None = None) -> None:
    """המעבר היחיד של מצב בוגרת. רושם היסטוריה באותה טרנזקציה. actor=None – המערכת (מאזין).

    action – נוסח הפעולה בהיסטוריה, כשיש נוסח מדויק יותר מ"מצב בוגרת: ..." (למשל חזרה אחרי תיקון תוצאה)."""
    old = st.grad_status
    if new not in GRAD_TRANSITIONS.get(old, frozenset()):
        raise InvalidMakeupTransition("graduate", old, new)
    st.grad_status = new
    if old is None:  # מעבר לבוגרת. חזרה מ"ממתינה לתעודה" לא משנה את "בוגרת מאז"
        st.status = StudentStatus.graduate
        st.grad_since = today()
    elif new == GradStatus.got_cert:
        st.grad_cert_date = today()
    record(db, "student", st.id, action or f"מצב בוגרת: {GRAD_STATUS_LABEL[new.value]}", actor=actor,
           old={"grad_status": old}, new={"grad_status": new}, reason=reason)
    db.flush()


def remaining_debts(db: Session, student_id: int) -> int:
    """כמה חובות עוד פתוחים (פתוחה או בתהליך). זה ה-X בתזכורת החצי-שנתית."""
    return db.query(Debt).filter(Debt.student_id == student_id, Debt.status.in_(list(OPEN_DEBT))).count()


def active_placements(db: Session, student_id: int) -> int:
    """בקשות השלמה פעילות (ממתינה, לבחור מועד, שובצה...). נשארות כשהתלמידה עוברת לבוגרת (עסקי §7.2.5 #3)."""
    return (db.query(MakeupRequest).join(MakeupRequest.debt)
            .filter(Debt.student_id == student_id, MakeupRequest.status.in_(list(ACTIVE_MR))).count())


# ---------------- 044: מעבר מרוכז וניהול רשומה ----------------

def suggested_graduates(db: Session) -> list[Student]:
    """רשימה מוצעת: תלמידות פעילות שמסיימות השנה (graduation_year) ויש להן חובות פתוחות."""
    from .school_calendar import school_year_bounds
    _, end = school_year_bounds(today())
    return [s for s in db.query(Student).filter(Student.status == StudentStatus.active,
                                                 Student.graduation_year == end.year)
            .order_by(Student.last_name, Student.first_name).all()
            if remaining_debts(db, s.id)]


def make_graduates(db: Session, ids: list[int], actor: User) -> int:
    """מעבר מרוכז לסטטוס "בוגרת – ללא תעודה" (UML §10.6: "סוף שנה עם חובות פתוחות").

    הכול או כלום: מזהה לא קיים, או תלמידה שכבר בוגרת או שאין לה חובות פתוחות – 400 לכל הבקשה, בלי לשנות דבר.
    המזכירה יכולה לאשר גם תלמידה שלא ברשימה המוצעת (למשל שנת סיום לא מעודכנת), כל עוד יש לה חובות פתוחות.
    החשבון ננעל מיד (ההתחברות נחסמת לפי הסטטוס). שיבוצים ובקשות פעילות נשארים כמו שהם.
    """
    ids = sorted(set(ids))
    if not ids:
        bad("לא נבחרו תלמידות")
    students = db.query(Student).filter(Student.id.in_(ids)).all()
    if len(students) != len(ids):
        bad("חלק מהתלמידות לא נמצאו. כדאי לרענן את המסך")
    already = [s.full_name for s in students if s.status != StudentStatus.active]
    if already:
        bad("כבר בוגרות: " + ", ".join(sorted(already)))
    no_debts = [s.full_name for s in students if not remaining_debts(db, s.id)]
    if no_debts:
        bad("אין חובות פתוחים, ולכן לא עוברות לבוגרות: " + ", ".join(sorted(no_debts)))
    for s in students:
        set_grad_status(db, s, GradStatus.no_cert, actor, reason="מעבר מרוכז בסוף שנה")
        _calls_for_placed(db, s)
    return len(students)


def _calls_for_placed(db: Session, st: Student) -> None:
    """עסקי §7.2.5 #3: מי שכבר שובצה לפני המעבר מקבלת מעכשיו גם צינתוק יום לפני, כמו כל בוגרת ששובצה.
    schedule_call לא מכפילה פריט קיים, ולכן בטוח לקרוא לה גם כשהצינתוק כבר תוכנן (החלטה 647)."""
    from .voice_calls import schedule_call
    for mr in (db.query(MakeupRequest).join(MakeupRequest.debt)
               .filter(Debt.student_id == st.id, MakeupRequest.status == MRStatus.placed).all()):
        schedule_call(db, mr)


# ---------------- 045: רישום בוגרת להשלמה ----------------
# המזכירות פותחת בקשה בשם הבוגרת עם יום וסיבה (POST /makeup-requests/duties/{id}/request, FIX7): "נעדרה" עוברת
# לאישור זכאות של המרכזת, ובאישור הבוגרת משובצת ליום שנבחר. "לא עברה" ו"דחייה מאושרת" משובצות מיד (החלטה 312).
# כשהבקשה מחכה ליום (היום בוטל, או "לא הגיעה" – הזכאות בתוקף), המזכירות בוחרת יום ומשבצת כאן, בפעולה אחת.

def assign(db: Session, st: Student, mr: MakeupRequest, slot: MakeupSlot | None, actor: User) -> dict:
    """שיבוץ בוגרת ליום השלמה בפעולה אחת, בשם הבוגרת (UML §3). ההודעות והצינתוק – כמו בכל שיבוץ."""
    from . import makeup_placement as placement
    if st.status != StudentStatus.graduate:
        bad("שיבוץ בפעולה אחת הוא לבוגרת בלבד. תלמידה פעילה בוחרת יום באזור האישי")
    if mr.debt.student_id != st.id:
        bad("בקשה לא נמצאה")
    if mr.status != MRStatus.awaiting_session_choice:
        bad("אפשר לשבץ כאן רק בקשה שהזכאות שלה אושרה ושמחכה ליום")
    res = placement.pick(db, mr, slot, actor)
    record(db, "makeup_request", mr.id, "המזכירות שיבצה בשם הבוגרת", actor=actor,
           new={"session_id": mr.slot_id})
    return res


def update_contact(db: Session, st: Student, phone: str | None, email: str | None, actor: User) -> None:
    """טלפון ומייל לכל בוגרת (עסקי §7.1.9 #2): אליהם יוצאות כל ההודעות, כי היא לא מתחברת."""
    if st.status != StudentStatus.graduate:
        bad("אפשר לערוך כאן רק בוגרת. פרטי תלמידה פעילה נערכים במסך התלמידות")
    phone = (phone or "").strip() or None
    email = (email or "").strip() or None
    if email and ("@" not in email or " " in email):
        bad("כתובת המייל אינה תקינה")
    old = {"phone": st.phone, "email": st.email}
    if old == {"phone": phone, "email": email}:
        return
    st.phone, st.email = phone, email
    record(db, "student", st.id, "עריכת פרטי קשר של בוגרת", actor=actor, old=old, new={"phone": phone, "email": email})


# ---------------- 047: תעודה ----------------

@bus.subscribe(bus.DutyClosed)
def on_duty_closed(db: Session, ev: bus.DutyClosed) -> None:
    """כל החובות של בוגרת נסגרו (עברה, נסגרה ידנית או בוטלה) ← "ממתינה לתעודה", והתראה לכל המזכירות."""
    st = ev.debt.student
    if st.status != StudentStatus.graduate or st.grad_status != GradStatus.no_cert:
        return
    if remaining_debts(db, st.id):
        return
    set_grad_status(db, st, GradStatus.waiting_cert, None, reason="כל החובות נסגרו")
    for s in secretaries(db):
        notify(db, s, "grad_done", f"כל החובות של {st.full_name} נסגרו – ממתינה לתעודה",
               link="/secretary/graduates", ref_type="student", ref_id=st.id,
               needs_action=True, action_label="לסימון \"קיבלה תעודה\"")


def mark_certificate(db: Session, st: Student, actor: User) -> None:
    """המזכירה מסמנת "קיבלה תעודה". רק בוגרת שממתינה לתעודה (⏳ התנאי לתעודה – עסקי §7.1.9 #5)."""
    if st.status != StudentStatus.graduate or st.grad_status != GradStatus.waiting_cert:
        bad("הבוגרת לא ממתינה לתעודה")
    set_grad_status(db, st, GradStatus.got_cert, actor)


# ---------------- 046: תזכורת חצי-שנתית ----------------

def next_reminder_date(d: date) -> date:
    """התאריך הקרוב (כולל היום) מתוך graduates.reminder_dates (יום.חודש)."""
    cands = [date(y, month, day) for y in (d.year, d.year + 1)
             for day, month in app_settings.get("graduates.reminder_dates")]
    return min(c for c in cands if c >= d)


def reminder_population(db: Session) -> list[Student]:
    """מי מקבלת תזכורת: בוגרת ללא תעודה, שלא ביקשו להפסיק לה תזכורות."""
    return (db.query(Student).filter(Student.status == StudentStatus.graduate,
                                     Student.grad_status == GradStatus.no_cert,
                                     Student.stop_reminders.is_(False))
            .order_by(Student.last_name, Student.first_name).all())


def prepare_grad_reminders(db: Session) -> GradReminder | None:
    """שבוע לפני התאריך: נוצרת רשימת הנמענות, והמזכירות מקבלות התראה שאפשר להוריד ממנה בוגרות.

    אידמפוטנטית: תזכורת אחת לכל תאריך (date ייחודי), וההתראה נשלחת רק כשהרשימה נוצרת.
    """
    target = next_reminder_date(today())
    if (target - today()).days > 7:
        return None
    rem = db.query(GradReminder).filter_by(date=target).first()
    if rem:
        return rem
    rem = GradReminder(date=target)
    db.add(rem)
    db.flush()
    for s in reminder_population(db):
        rem.recipients.append(GradReminderRecipient(student_id=s.id))
    db.flush()
    for sec in secretaries(db):
        notify(db, sec, "grad_reminder_ready", f"תזכורת חצי-שנתית לבוגרות מוכנה ({len(rem.recipients)} בוגרות)",
               body=f"תישלח ב-{fmt_date(target)}. אפשר להוריד בוגרות מהרשימה עד אז", link="/secretary/graduates",
               group_key=f"grad-reminder-{rem.id}")
    return rem


def reminder_text(n: int) -> tuple[str, str]:
    """נוסח ההודעה (עסקי §7.2.5 #1)."""
    return "טרם קיבלת תעודה", f"נותרו לך {n} השלמות. לפרטים פני למזכירות בטלפון {settings.secretary_phone}"


def send_grad_reminder(db: Session, rem: GradReminder, actor: User | None = None) -> int:
    """שליחה בכל הערוצים. מדלגת על מי שהמזכירה הורידה, ועל מי שכבר לא "ללא תעודה" (סגרה את כל החובות בשבוע
    שעבר מאז שהרשימה הוכנה, או נעצרו לה התזכורות)."""
    if rem.status != "prepared":
        bad("התזכורת כבר נשלחה")
    n = 0
    for r in rem.recipients:
        st = r.student
        if r.removed or st.grad_status != GradStatus.no_cert or st.stop_reminders:
            continue
        title, body = reminder_text(remaining_debts(db, st.id))
        notify(db, st, "grad_reminder", title, body=body, channels=tuple(rem.channels or ("email", "call")))
        n += 1
    rem.status = "sent"
    record(db, "grad_reminder", rem.id, "שליחת תזכורת חצי-שנתית", actor=actor, new={"sent": n})
    return n


def toggle_recipient(db: Session, x: GradReminderRecipient, actor: User) -> bool:
    """הורדה מהרשימה (או החזרה), רק לפני השליחה."""
    rem = db.get(GradReminder, x.reminder_id)
    if rem is None or rem.status != "prepared":
        bad("התזכורת כבר נשלחה, ואי אפשר לשנות את הרשימה")
    x.removed = not x.removed
    x.removed_by_id = actor.id if x.removed else None
    record(db, "grad_reminder", x.reminder_id, "הורדה מהרשימה" if x.removed else "החזרה לרשימה", actor=actor,
           new={"student_id": x.student_id})
    return x.removed


def run_semiannual(db: Session) -> dict:
    """המשימה graduates.semiannual (טכנולוגי §6): שבוע לפני – הרשימה, ובתאריך – שליחה."""
    rem = prepare_grad_reminders(db)
    sent = 0
    for r in db.query(GradReminder).filter(GradReminder.status == "prepared", GradReminder.date <= today()).all():
        sent += send_grad_reminder(db, r)
    return {"prepared": rem.id if rem else None, "sent": sent}
