"""בקשות דחייה (P1, #161; עסקי §6.1.4, §6.2.1; טכנולוגי §4.5; UML §10.3).

תלמידה שיודעת מראש שלא תוכל לעשות מבחן מגישה בקשה. מרכזת המקצוע מאשרת או דוחה (עם נימוק חובה). אישור:
"נדחה באישור" במבחן המקורי (`attendance.mark_postponed`, לא נספר כחוסר), וחובה בעילה "דחייה מאושרת" שבקשת
ההשלמה שלה מתחילה ב"לבחור מועד" (`makeup.create_debt`). בחירת המועד עצמה שייכת להשלמות (M4).

מעברי הסטטוס נבדקים במודל (`models.POSTPONE_TRANSITIONS`): ממתינה ← אושרה / נדחתה / בוטלה / לא טופלה.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..clock import now, today
from ..models import (
    AttendanceResult, AttStatus, Debt, DebtReason, DebtStatus, Event, EventStatus, PostponeRequest, PostponeStatus,
    Student, User,
)
from ..security import bad
from . import app_settings, bus, postpone_details
from .attendance import approver_for_list, mark_postponed
from .events import POSTPONE_TYPES, student_event_link
from .groups import participant_ids
from .history import already_handled, handled_by_name, record
from .makeup import create_debt, set_debt_status
from .notify import mark_handled, notify
from .school_calendar import SchoolDays
from .util import POSTPONE_STATUS_LABEL, fmt_date

OTHER_REASON = "אחר"
WAITING_MESSAGE = "עד שתתקבל תשובה, המבחן מתקיים במועדו"
APPROVED_MESSAGE = "הבקשה אושרה. אפשר לבחור יום השלמה"


def reasons(db: Session | None = None) -> list[str]:
    return list(app_settings.get("postponement.reasons", db) or [])


def last_day(db: Session, event: Event) -> date:
    """היום האחרון להגשה: יום הלימודים האחרון שלפני המבחן (ממצא F13; "עד יום לפני" = עד סוף אותו יום)."""
    return SchoolDays(db).add(event.date, -1)


def is_urgent(db: Session, event: Event, on: date | None = None) -> bool:
    """בקשה שמוגשת פחות מ-`postponement.urgent_days` ימים לפני המבחן (ממצא F2)."""
    return (event.date - (on or today())).days < app_settings.get("postponement.urgent_days", db)


def clean_reason(db: Session, reason: str | None, text: str | None) -> tuple[str, str | None]:
    """עילה מהרשימה, או טקסט חופשי. "אחר" (או בלי עילה) מחייב טקסט; עילה שלא ברשימה היא שגיאה."""
    reason = (reason or "").strip()
    text = (text or "").strip() or None
    if reason and reason != OTHER_REASON and reason not in reasons(db):
        bad("יש לבחור עילה מהרשימה, או לכתוב סיבה")
    if (not reason or reason == OTHER_REASON) and text is None:
        bad("יש לבחור עילה מהרשימה, או לכתוב סיבה")
    return (reason or OTHER_REASON), text


def request_dict(r: PostponeRequest) -> dict:
    """הבקשה כפי שהתלמידה רואה אותה. נימוק הדחייה מוצג לה (עסקי §6.1.4)."""
    return {"id": r.id, "event_id": r.event_id, "status": r.status.value,
            "status_label": POSTPONE_STATUS_LABEL[r.status.value], "reason": r.reason, "reason_text": r.reason_text,
            "details": r.details, "note": r.note,
            "decision_note": r.decision_note if r.status == PostponeStatus.rejected else None}


def _blocking_duty(db: Session, event_id: int, student_id: int) -> Debt | None:
    """חובה לא מבוטלת למבחן שאישור דחייה לא יכול לעקוף. רק "נעדרה" פתוחה מתבטלת באישור (`_release_old_duty`)."""
    for d in db.query(Debt).filter(Debt.student_id == student_id, Debt.event_id == event_id,
                                   Debt.status != DebtStatus.cancelled).all():
        if d.status == DebtStatus.open and d.reason != DebtReason.postponement_approved:
            continue
        return d
    return None


def moved_to_makeup(db: Session, event: Event, student_id: int) -> bool:
    """התלמידה כבר עברה להשלמה של המבחן הזה בלי בקשת דחייה משלה (למשל השלמת קודש בשרשרת, החלטה 834):
    "נדחה באישור" במבחן, או חובה שאישור דחייה לא יכול לעקוף. אין לה מה לבקש, והגשה הייתה נתקעת אצל המרכזת
    (החלטה 1500; עסקי §5.2.5, §6.2.1)."""
    row = db.query(AttendanceResult).filter_by(event_id=event.id, student_id=student_id).first()
    if row is not None and row.outcome == AttStatus.postponed:
        return True
    return _blocking_duty(db, event.id, student_id) is not None


def postpone_state(db: Session, event: Event, student_id: int) -> dict:
    """מה מוצג בחלונית: הכפתור, או סטטוס הבקשה במקום הכפתור (עם ביטול כשהיא ממתינה).
    moved_to_makeup: התלמידה כבר עברה להשלמה, ובמקום הכפתור מוצג "עבר להשלמה"."""
    reqs = db.query(PostponeRequest).filter_by(event_id=event.id, student_id=student_id).order_by(
        PostponeRequest.id.desc()).all()
    latest = reqs[0] if reqs else None
    rejected = any(r.status == PostponeStatus.rejected for r in reqs)
    deadline = last_day(db, event)
    deadline_ok = today() <= deadline
    allowed = event.type in POSTPONE_TYPES and event.postponable and event.status == EventStatus.published
    free = latest is None or latest.status == PostponeStatus.cancelled  # אחרי ביטול אפשר להגיש שוב; אחרי דחייה לא
    moved = free and moved_to_makeup(db, event, student_id)
    open_ = allowed and free and not rejected and not moved
    return {
        "show_button": open_,
        "can_submit": open_ and deadline_ok,
        "deadline_passed": not deadline_ok,
        "deadline": deadline.isoformat(),
        "moved_to_makeup": moved,
        "detail_kinds": dict(postpone_details.DETAIL_KIND_BY_REASON),
        "request": None if latest is None else request_dict(latest),
    }


def submit(db: Session, event: Event, student: Student, reason: str | None, reason_text: str | None,
           actor: User, details: dict | None = None, note: str | None = None) -> PostponeRequest:
    if student.id not in participant_ids(event):
        bad("התלמידה אינה משתתפת במבחן")
    st = postpone_state(db, event, student.id)
    if not st["can_submit"]:
        status = st["request"]["status"] if st["request"] else None
        if status in ("pending", "approved"):
            bad("כבר יש בקשת דחייה פעילה למבחן הזה")
        if status == "rejected":
            bad("הבקשה נדחתה, ואי אפשר להגיש שוב")
        if st["moved_to_makeup"]:
            bad("המבחן הזה כבר עבר אצלך להשלמה, ואין צורך בבקשת דחייה")
        if st["show_button"] and st["deadline_passed"]:
            bad("אפשר להגיש בקשת דחייה עד יום הלימודים האחרון שלפני המבחן")
        bad("אי אפשר להגיש בקשת דחייה למבחן הזה")
    reason, reason_text = clean_reason(db, reason, reason_text)
    clean = postpone_details.clean_details(reason, details)
    note = postpone_details.clean_note(note)
    by_secretary = actor.student_id != student.id
    urgent = is_urgent(db, event)
    r = PostponeRequest(student_id=student.id, event_id=event.id, reason=reason, reason_text=reason_text, details=clean, note=note,
                        submitted_by_id=actor.id if by_secretary else None, urgent=urgent,
                        status=PostponeStatus.pending)
    try:
        with db.begin_nested():  # לחיצה כפולה: האינדקס הייחודי עוצר את השנייה, והשגיאה נקייה
            db.add(r)
            db.flush()
    except IntegrityError:
        bad("כבר יש בקשת דחייה פעילה למבחן הזה")
    record(db, "postpone", r.id, "הוגשה בקשת דחייה" + (" (על ידי מזכירה)" if by_secretary else ""), actor=actor,
           new={"status": r.status, "reason": reason, "urgent": urgent,
                                                      **({"details": postpone_details.summary(clean)} if clean else {}),
                                                      **({"note": note} if note else {})})
    if by_secretary:
        notify(db, student, "postpone_by_secretary", f"המזכירות הגישה בשמך בקשת דחייה: {event.title}",
               body=WAITING_MESSAGE, link="/me/requests")
    coord = approver_for_list(db, event)
    if urgent:
        # דחופה: התראה מיידית (פעמון ומייל), ולא רק הסיכום היומי
        notify(db, coord, "postpone_new", f"בקשת דחייה דחופה: {student.full_name}",
               body=f"{event.title}, {fmt_date(event.date)}", link="/postpone", channels=("in_app", "email"), urgent=True,
               ref_type="postpone", ref_id=r.id, needs_action=True)
    else:
        # בפעמון בלבד: בסיכום היומי הבקשה מופיעה פעם אחת, דרך הספק postpone (החלטות 205, 1160)
        notify(db, coord, "postpone_new", f"בקשת דחייה: {student.full_name}",
               body=f"{event.title}, {fmt_date(event.date)}", link="/postpone", channels=("in_app",),
               ref_type="postpone", ref_id=r.id)
    return r


def cancel(db: Session, r: PostponeRequest, actor: User) -> None:
    if r.status != PostponeStatus.pending:
        bad("אפשר לבטל רק בקשה שממתינה")
    r.status = PostponeStatus.cancelled
    mark_handled(db, "postpone", r.id, None, kind="postpone_new")
    record(db, "postpone", r.id,
           "התלמידה ביטלה" if actor.student_id == r.student_id else "המזכירות ביטלה בשם התלמידה",
           actor=actor, new={"status": r.status})
    notify(db, approver_for_list(db, r.event), "postpone_cancelled", f"{r.student.full_name} ביטלה בקשת דחייה",
           body=r.event.title, channels=("digest",), ref_type="postpone", ref_id=r.id)


def handled_message(db: Session, r: PostponeRequest) -> str:
    """בקשה שכבר לא ממתינה: מי טיפלה בה (FIX70, החלטה 1421). התלמידה ביטלה – "(התלמידה ביטלה)" כמו קודם."""
    if r.status == PostponeStatus.cancelled:
        return already_handled(None, "התלמידה ביטלה")
    return already_handled(handled_by_name(db, r.decided_by_id, "postpone", r.id),
                           POSTPONE_STATUS_LABEL.get(r.status.value))


def decide(db: Session, r: PostponeRequest, actor: User, approve: bool, note: str | None, *,
           private: bool = False, typed_by: User | None = None) -> None:
    """private: הנימוק נשמר רק בהיסטוריה, והתלמידה רואה רק את ההחלטה (תפקיד-על, R1).
    typed_by: מזכירה שאישרה בשם המרכזת `actor` (R2, #241)."""
    if r.status != PostponeStatus.pending:
        bad(handled_message(db, r))
    note = (note or "").strip() or None
    if not approve and not note:
        bad("דחייה מחייבת נימוק")
    if approve and r.student_id not in participant_ids(r.event):
        # הגנה: הבקשה מתבטלת כשהיא יוצאת מהרשימה, אבל אישור לא יוצר חובה למבחן שהיא לא רשומה אליו (FIX62, החלטה 1320)
        bad("אי אפשר לאשר: התלמידה כבר לא ברשימת הנבחנות של המבחן")
    if approve:
        _check_duty_allows_approval(db, r)  # לפני כל שינוי: אישור לא דורס חובה שכבר בטיפול או שנסגרה (החלטה 370)
    r.status = PostponeStatus.approved if approve else PostponeStatus.rejected
    r.decided_by_id = actor.id
    r.decision_note = None if private else note
    r.decided_at = now()
    mark_handled(db, "postpone", r.id, actor, kind="postpone_new")
    record(db, "postpone", r.id, "אושרה" if approve else "נדחתה", actor=actor, typed_by=typed_by, reason=note,
           approver=typed_by or actor, new={"status": r.status})
    if not approve:
        notify(db, r.student, "postpone_decision", f"בקשת הדחייה ב{r.event.title} נדחתה",
               body=None if private else f"נימוק: {note}",
               link=student_event_link(r.event), ref_type="postpone", ref_id=r.id)
        return
    # "נדחה באישור" במבחן המקורי (הדרך היחידה לכתוב אותו), ולא נספר כחוסר
    mark_postponed(db, r.event, r.student_id, actor)
    _release_old_duty(db, r, actor)
    if create_debt(db, r.student, r.event, DebtReason.postponement_approved, actor) is None:
        bad("אי אפשר לאשר: כבר יש חובה למבחן הזה")  # הגנה: הבדיקה שלפני האישור אמורה לתפוס את זה קודם
    notify(db, r.student, "postpone_decision", f"הבקשה אושרה: {r.event.title}",
           body=APPROVED_MESSAGE, link="/me/makeups", action_label="ההשלמות שלי", ref_type="postpone",
           ref_id=r.id)
    bus.publish(db, bus.PostponementApproved(request=r, actor=actor))


def _check_duty_allows_approval(db: Session, r: PostponeRequest) -> None:
    """אישור דורש שלא תהיה חובה לא מבוטלת למבחן, חוץ מ"נעדרה" פתוחה (היא מתבטלת באישור, `_release_old_duty`).
    חובה בטיפול או שנסגרה: 400, כדי לא לדרוס את התוצאה ולא לשלוח "בחרי מועד" בלי חובה חדשה."""
    d = _blocking_duty(db, r.event_id, r.student_id)
    if d is not None:
        if d.status == DebtStatus.in_progress:
            bad("אי אפשר לאשר: כבר יש השלמה בטיפול למבחן הזה")
        if d.status in (DebtStatus.closed_passed, DebtStatus.closed_manual):
            bad("אי אפשר לאשר: החובה למבחן הזה כבר נסגרה")
        bad("אי אפשר לאשר: כבר יש חובה למבחן הזה")


def _release_old_duty(db: Session, r: PostponeRequest, actor: User) -> None:
    """אישור אחרי המבחן: חובה פתוחה (נעדרה) שעוד אין לה בקשה מתבטלת, כדי שתיווצר החובה "דחייה מאושרת".
    חובה שכבר בתהליך או שנסגרה נשארת, והחובה החדשה לא נוצרת (חובה אחת לא מבוטלת לכל מבחן, §4.6)."""
    d = db.query(Debt).filter(Debt.student_id == r.student_id, Debt.event_id == r.event_id,
                              Debt.status == DebtStatus.open, Debt.reason != DebtReason.postponement_approved).first()
    if d is not None:
        set_debt_status(db, d, DebtStatus.cancelled, actor, "דחייה מאושרת")


def expire_unhandled(db: Session) -> dict:
    """משימה יומית: ביום המבחן בקשה שעוד ממתינה מסומנת "לא טופלה", והמבחן מתקיים במועדו (ממצא F2).
    אידמפוטנטית: רק בקשות שעדיין ממתינות."""
    n = 0
    for r in (db.query(PostponeRequest).join(Event, Event.id == PostponeRequest.event_id)
              .filter(PostponeRequest.status == PostponeStatus.pending, Event.date <= today()).all()):
        r.status = PostponeStatus.expired
        mark_handled(db, "postpone", r.id, None, kind="postpone_new")
        record(db, "postpone", r.id, "לא טופלה עד יום המבחן", actor=None, new={"status": r.status})
        notify(db, r.student, "postpone_decision", f"בקשת הדחייה ב{r.event.title} לא טופלה",
               body="המבחן מתקיים במועדו", link=student_event_link(r.event), ref_type="postpone", ref_id=r.id)
        notify(db, approver_for_list(db, r.event), "postpone_expired", f"בקשת דחייה לא טופלה: {r.student.full_name}",
               body=r.event.title, channels=("digest",), ref_type="postpone", ref_id=r.id)
        n += 1
    return {"expired": n}


def my_requests(db: Session, student_id: int) -> list[dict]:
    """"הבקשות שלי": כל הבקשות של התלמידה, עם הפניה להשלמה כשאושרו."""
    out = []
    for r in db.query(PostponeRequest).filter_by(student_id=student_id).order_by(PostponeRequest.id.desc()).all():
        d = request_dict(r)
        duty = (db.query(Debt).filter(Debt.student_id == student_id, Debt.event_id == r.event_id,
                                      Debt.reason == DebtReason.postponement_approved,
                                      Debt.status != DebtStatus.cancelled).first()
                if r.status == PostponeStatus.approved else None)
        d.update({"event": r.event.title, "event_date": r.event.date.isoformat(),
                  "created_at": r.created_at.isoformat(), "by_secretary": r.submitted_by_id is not None,
                  "urgent": r.urgent, "can_cancel": r.status == PostponeStatus.pending,
                  "makeup_link": "/me/makeups" if duty is not None else None})
        out.append(d)
    return out
