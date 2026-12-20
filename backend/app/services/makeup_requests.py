"""בקשת השלמה וזכאות (משימה M3, #148): כרטיסי החובות של התלמידה, פתיחת בקשה, אישור זכאות ותזכורת.

עסקי §7.1.3, §7.2.1, §12 #14; טכנולוגי §4.6, §5.6, §6, §10.2; UML §7.5, §10.5, §12.

- כל מעבר סטטוס עובר דרך makeup.set_mr_status / set_debt_status (היסטוריה + flush).
- "בקשה" של התלמידה היא רק קיבוץ בממשק: לכל חובה נפתחת בקשת השלמה נפרדת, ו-batch_id מקשר ביניהן.
- הכרטיס של התלמידה (duty_card) הוא חוזה ציבורי: גם הלוח של התלמידה (S1) יכול להשתמש בו.
"""
from __future__ import annotations

import uuid
from typing import Iterable

from sqlalchemy.orm import Session

from ..clock import today
from ..models import ACTIVE_MR, OPEN_DEBT, Debt, DebtReason, DebtStatus, MakeupRequest, MRStatus, Notification, User
from ..security import active_substitute, bad
from . import app_settings
from .history import record
from .makeup import active_request, default_call_pref, set_debt_status, subject_coordinator
from .notify import notify
from .school_calendar import SchoolDays
from .util import DEBT_REASON_LABEL, DEBT_REASON_STUDENT, MR_STATUS_LABEL, fmt_time

# ---------------- 028: הכרטיס של התלמידה ----------------

NO_REQUEST = ("טרם הוגשה בקשה", "request")
# הסטטוסים בניסוח שפונה לתלמידה (עסקי §7.2.1 #3), והפעולה הבאה בכרטיס (M4, החלטה 320).
# request = כפתור "השלמה" (יום וסיבה), pending = ממתינה לאישור המרכזת (היום באפור; אפשר להחליף יום או לבטל),
# pick = בחירת יום, assigned = פרטי השיבוץ (צינתוק, החלפת יום, ביטול).
STUDENT_STATUS: dict[MRStatus, tuple[str, str | None]] = {
    MRStatus.awaiting_eligibility: ("ממתינה לאישור המרכזת", "pending"),
    MRStatus.awaiting_session_choice: ("אפשר לבחור יום השלמה", "pick"),
    MRStatus.placed: ("שובצת", "assigned"),
}
RESULT_LABEL = {"passed": "עברה", "failed": "לא עברה", "no_show": "לא הגיעה"}


def student_status(debt: Debt) -> tuple[str, str | None]:
    """המיפוי היחיד מהסטטוס הפנימי לניסוח לתלמידה ולפעולה הבאה. חובה בלי בקשה פעילה: אפשר להגיש בקשה."""
    a = active_request(debt)
    if a is None:
        return NO_REQUEST
    if a.status == MRStatus.awaiting_eligibility and a.see_me_at is not None:
        return ("המרכזת מבקשת שתגשי אליה", "pending")
    return STUDENT_STATUS[a.status]


def open_duties(db: Session, student_id: int) -> list[Debt]:
    """רק חובות שעוד צריך להשלים (עסקי §7.2.1 #2): בלי סגורות ובלי מבוטלות."""
    return (db.query(Debt).filter(Debt.student_id == student_id, Debt.status.in_(list(OPEN_DEBT)))
            .order_by(Debt.created_at, Debt.id).all())


def duty_card(db: Session, d: Debt) -> dict:
    """כרטיס חובה לתלמידה (עסקי §7.2.1 #1). בלי היסטוריית ניסיונות ובלי נימוקים פנימיים.
    slot.pending = היום עוד לא אושר (מוצג באפור, הצעה §4)."""
    from .makeup_placement import approval_mode, needs_approval, pending_change
    from .coordinator_prefs import APPROVAL_IN_PERSON
    label, action = student_status(d)
    a = active_request(d)
    card = {"id": d.id, "subject": d.subject.name if d.subject else d.event.title, "event": d.event.title,
            "event_date": d.event.date.isoformat(), "reason": DEBT_REASON_STUDENT[d.reason.value],
            "reason_code": d.reason.value, "status": a.status.value if a else None, "status_label": label,
            "next_action": action, "attempts": len(d.requests),
            "request_opened_at": a.created_at.isoformat() if a else None, "request_id": a.id if a else None,
            "needs_approval": needs_approval(d),
            "in_person": needs_approval(d) and approval_mode(db, d) == APPROVAL_IN_PERSON,
            "request_reason": a.request_reason if a else None}
    if a and a.status in (MRStatus.placed, MRStatus.awaiting_eligibility) and a.slot:
        card["slot"] = {"id": a.slot.id, "date": a.slot.date.isoformat(), "time": fmt_time(a.slot.time),
                        "pending": a.status != MRStatus.placed}
    if a and a.status == MRStatus.placed and a.slot:
        card["call_pref"] = a.call_pref.value
        card["can_request_change"] = (a.slot.date - today()).days >= 1
        cr = pending_change(db, a)
        card["change_request_pending"] = cr is not None
        if cr is not None and cr.new_slot is not None:
            card["change_to"] = {"date": cr.new_slot.date.isoformat(), "time": fmt_time(cr.new_slot.time)}
    return card


# ---------------- 029, 030: פתיחת בקשה ----------------

def _check_can_open(db: Session, debt: Debt) -> None:
    if debt.status not in OPEN_DEBT:
        bad(f"החובה ב{debt.event.title} כבר סגורה")
    a = active_request(debt)
    if a is not None:
        if debt.reason == DebtReason.postponement_approved and a.status == MRStatus.awaiting_session_choice:
            bad(f"ל{debt.event.title} לא צריך בקשה: אפשר לבחור מועד")
        bad(f"יש כבר בקשה פעילה ל{debt.event.title}")
    max_attempts = app_settings.get("makeups.max_attempts", db)
    if max_attempts and len(debt.requests) >= max_attempts:
        bad(f"הגעת למספר הניסיונות המרבי ב{debt.event.title}")


def open_requests(db: Session, debts: Iterable[Debt], actor: User) -> list[MakeupRequest]:
    """בקשה נפרדת (ניסיון חדש) לכל חובה, ב"ממתינה לזכאות". batch_id אחד לכל מה שנשלח יחד (§4.6, §7.2.1 #4).

    הכול או כלום: קודם בודקים את כל החובות, ורק אז יוצרים. actor שאינה התלמידה עצמה = המזכירות פתחה בשמה
    (עסקי §7.1.3 #1); זה נשמר ב-opened_by ובהיסטוריה, והתלמידה מקבלת הודעה.
    """
    debts = list({d.id: d for d in debts}.values())
    if not debts:
        bad("יש לסמן חובות")
    if len({d.student_id for d in debts}) > 1:
        bad("כל החובות בבקשה צריכות להיות של אותה תלמידה")
    for debt in debts:
        _check_can_open(db, debt)
    student = debts[0].student
    by_secretary = actor.student_id != student.id
    batch = str(uuid.uuid4())
    out = []
    for debt in debts:
        mr = MakeupRequest(debt_id=debt.id, attempt_no=len(debt.requests) + 1, opened_by_id=actor.id,
                           batch_id=batch, status=MRStatus.awaiting_eligibility, call_pref=default_call_pref())
        db.add(mr)
        db.flush()
        debt.requests.append(mr)
        if debt.status == DebtStatus.open:
            set_debt_status(db, debt, DebtStatus.in_progress, actor)
        record(db, "makeup_request", mr.id, "נפתחה בקשה" + (" על ידי המזכירות בשם התלמידה" if by_secretary else ""),
               actor=actor, new={"status": mr.status, "attempt_no": mr.attempt_no, "batch_id": batch})
        for coord in _approvers(db, debt):
            notify(db, coord, "eligibility_new", f"בקשת זכאות להשלמה: {student.full_name}", body=debt.event.title,
                   link="/coordinator/eligibility", channels=("digest",),
                   group_key=f"elig-new-{coord.id}-{today().isoformat()}")
        out.append(mr)
    if by_secretary:
        notify(db, student, "makeup_request_by_secretary", "המזכירות פתחה בשמך בקשת השלמה",
               body=", ".join(d.event.title for d in debts), link="/me/makeups")
    return out


def _approvers(db: Session, debt: Debt) -> list[User]:
    """מרכזת המקצוע, ואם היא "לא זמינה" – גם המחליפה שלה (BR-04)."""
    coord = subject_coordinator(db, debt)
    if coord is None:
        return []
    sub = active_substitute(db, coord.id)
    return [coord] + ([sub] if sub and sub.id != coord.id else [])


# ---------------- 031: אישור זכאות ----------------

def previous_attempts(mr: MakeupRequest) -> list[dict]:
    """הניסיונות הקודמים של אותה חובה ותוצאותיהם (עסקי §7.1.3 #2)."""
    out = []
    for p in sorted(mr.debt.requests, key=lambda r: r.attempt_no):
        if p.id == mr.id or p.attempt_no >= mr.attempt_no:
            continue
        result = p.result.value if p.result else None
        out.append({"attempt": p.attempt_no, "status": p.status.value, "result": result,
                    "result_label": RESULT_LABEL[result] if result else MR_STATUS_LABEL[p.status.value]})
    return out


def queue_row(db: Session, mr: MakeupRequest, sd: SchoolDays | None = None) -> dict:
    d = mr.debt
    st = d.student
    sd = sd or SchoolDays(db)
    waiting = sd.between(mr.created_at.date(), today())
    return {"id": mr.id, "duty_id": d.id, "student": st.full_name, "student_id": st.id,
            "home_class": st.home_class.name if st.home_class else None, "graduate": st.status.value == "graduate",
            "event": d.event.title, "event_date": d.event.date.isoformat(),
            "subject": d.subject.name if d.subject else None, "reason": d.reason.value,
            "reason_label": DEBT_REASON_LABEL[d.reason.value], "attempt": mr.attempt_no,
            "previous": previous_attempts(mr), "opened_by": mr.opened_by.full_name if mr.opened_by else None,
            "by_secretary": mr.opened_by is not None and mr.opened_by.student_id != st.id,
            "created_at": mr.created_at.isoformat(), "waiting_school_days": waiting,
            "overdue": waiting >= app_settings.get("makeups.eligibility_reminder_days", db),
            # M4: היום והסיבה שהתלמידה בחרה, ו"תגשי אליי"
            "slot": {"id": mr.slot.id, "date": mr.slot.date.isoformat(), "time": fmt_time(mr.slot.time)} if mr.slot else None,
            "request_reason": mr.request_reason, "see_me": mr.see_me_at is not None}


def eligibility_queue(db: Session, subject_ids: set[int], owner_ids: set[int]) -> list[MakeupRequest]:
    """בקשות שממתינות לזכאות בתחום של המרכזת: המקצועות שלה, ובלי מקצוע – מבחנים שלה (BR-20)."""
    rows = (db.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.awaiting_eligibility)
            .order_by(MakeupRequest.created_at, MakeupRequest.id).all())
    return [mr for mr in rows if (mr.debt.subject_id in subject_ids if mr.debt.subject_id is not None
                                  else mr.debt.event.owner_id in owner_ids)]


def decide_eligibility(db: Session, mrs: list[MakeupRequest], actor: User, approve: bool, note: str | None) -> None:
    """אישור מרוכז, או דחייה של בקשה אחת עם נימוק חובה (עסקי §7.1.3 #3).

    מאז M4 זה אישור בקשת ההשלמה עצמה (יום וסיבה): באישור – שובצה ליום שבחרה (makeup_placement.decide).
    """
    from .makeup_placement import decide
    decide(db, mrs, actor, approve, note)


def all_awaiting_eligibility(db: Session) -> list[MakeupRequest]:
    """כל הבקשות שממתינות לזכאות במוסד (התור של תפקיד-על, #201)."""
    return (db.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.awaiting_eligibility)
            .order_by(MakeupRequest.created_at, MakeupRequest.id).all())


def super_may_decide(db: Session, mr: MakeupRequest, row: dict | None = None) -> bool:
    """תפקיד-על רשאית להחליט במקום המרכזת: יום ההשלמה שנבחר קרוב (דחוף), או שהבקשה ממתינה
    makeups.eligibility_reminder_days ימי לימודים או יותר (המרכזת לא ענתה בזמן)."""
    from .super_role import urgent_by_date
    row = row or queue_row(db, mr)
    return urgent_by_date(db, mr.slot.date if mr.slot else None) or bool(row["overdue"])


def decide_eligibility_by_super(db: Session, mrs: list[MakeupRequest], actor: User, approve: bool,
                                note: str | None, others: list[MakeupRequest]) -> None:
    """בעלת תפקיד-על מחליטה במקום מרכזת המקצוע (#201). כל בקשה שאינה בתחום שלה (others) חייבת להיות דחופה או
    באיחור (403), וסיבה חובה (400). המרכזת מקבלת הודעה, וההחלטה נרשמת בהיסטוריה בשם בעלת התפקיד; התלמידה רואה רק
    את ההחלטה. לא על בקשה שהיא עצמה פתחה. בלי commit."""
    from . import super_role
    from ..security import forbid
    if any(mr.opened_by_id == actor.id for mr in others):
        forbid(super_role.OWN_REQUEST)
    sd = SchoolDays(db)
    allowed = all(super_may_decide(db, mr, queue_row(db, mr, sd)) for mr in others)
    reason = super_role.check(allowed, False, note)
    decide_eligibility(db, mrs, actor, approve, reason)
    for mr in others:
        mr.eligibility_note = None  # הסיבה – למרכזת ובהיסטוריה בלבד, לא לתלמידה
        d = mr.debt
        super_role.record_and_notify(
            db, actor, entity_type="makeup_request", entity_id=mr.id,
            action="החלטת זכאות של תפקיד-על במקום המרכזת", coordinators=_approvers(db, d),
            what=f"בקשת ההשלמה של {d.student.full_name} ב{d.event.title}", reason=reason,
            link="/coordinator/eligibility", ref_type="makeup_request", ref_id=mr.id, approved=approve)


# ---------------- 048: תזכורת ----------------

def run_eligibility_reminders(db: Session) -> dict:
    """המשימה makeups.eligibility_reminders (§6): בקשה שממתינה לזכאות X ימי לימודים או יותר
    (makeups.eligibility_reminder_days) נכנסת שוב לסיכום היומי של המרכזת, כתזכורת שדורשת טיפול.

    רצה רק ביום לימודים. אידמפוטנטית: תזכורת אחת לכל בקשה ונמענת (ref_type/ref_id). התזכורת חוזרת בכל
    סיכום עד שהמרכזת מחליטה (סימון "טופל" אוטומטי) או מסמנת "טופל" בעצמה (החלטה 144).
    """
    sd = SchoolDays(db)
    if not sd.is_school_day(today()):
        return {"reminded": 0, "skipped": "not_school_day"}
    days = app_settings.get("makeups.eligibility_reminder_days", db)
    n = 0
    for mr in db.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.awaiting_eligibility).all():
        waiting = sd.between(mr.created_at.date(), today())
        if waiting < days:
            continue
        for coord in _approvers(db, mr.debt):
            exists = db.query(Notification.id).filter_by(user_id=coord.id, kind="eligibility_reminder",
                                                         ref_type="makeup_request", ref_id=mr.id).first()
            if exists:
                continue
            d = mr.debt
            notify(db, coord, "eligibility_reminder",
                   f"תזכורת: בקשת זכאות ממתינה {waiting} ימי לימודים – {d.student.full_name}",
                   body=f"{d.event.title} · ניסיון {mr.attempt_no}", link="/coordinator/eligibility",
                   channels=("digest",), needs_action=True, ref_type="makeup_request", ref_id=mr.id,
                   action_label="לאישור זכאות")
            n += 1
    return {"reminded": n}


__all__ = ["ACTIVE_MR", "all_awaiting_eligibility", "decide_eligibility", "decide_eligibility_by_super", "duty_card", "eligibility_queue", "open_duties", "open_requests",
           "previous_attempts", "queue_row", "run_eligibility_reminders", "student_status", "super_may_decide"]
