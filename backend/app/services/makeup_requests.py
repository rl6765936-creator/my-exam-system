"""בקשת השלמה וזכאות (משימה M3, #148): כרטיסי החובות של התלמידה, פתיחת בקשה, אישור זכאות ותזכורת.

עסקי §7.1.3, §7.2.1, §12 #14; טכנולוגי §4.6, §5.6, §6, §10.2; UML §7.5, §10.5, §12.

- כל מעבר סטטוס עובר דרך makeup.set_mr_status / set_debt_status (היסטוריה + flush).
- "בקשה" של התלמידה היא רק קיבוץ בממשק: לכל חובה נפתחת בקשת השלמה נפרדת, ו-batch_id מקשר ביניהן.
- הכרטיס של התלמידה (duty_card) הוא חוזה ציבורי: גם הלוח של התלמידה (S1) יכול להשתמש בו.
"""
from __future__ import annotations

import uuid
from typing import Iterable

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, contains_eager, selectinload

from ..clock import today
from ..models import (
    ACTIVE_MR, OPEN_DEBT, Debt, DebtReason, DebtStatus, Event, MakeupRequest, MRStatus, Notification, Student, User,
)
from ..security import bad, substitute_chain
from . import app_settings
from .coordinator_prefs import SECRETARY_ELIGIBILITY, secretary_allowed
from .history import record
from . import voice_calls
from .makeup import active_request, default_call_pref, set_debt_status, subject_coordinator
from .notify import notify
from .school_calendar import SchoolDays
from .util import DEBT_REASON_LABEL, DEBT_REASON_STUDENT, MR_STATUS_LABEL, fmt_date, fmt_time

# ---------------- 028: הכרטיס של התלמידה ----------------

NO_REQUEST = ("טרם הוגשה בקשה", "request")
# הסטטוסים בניסוח שפונה לתלמידה (עסקי §7.2.1 #3), והפעולה הבאה בכרטיס (M4, החלטה 320).
# request = כפתור "השלמה" (יום וסיבה), pending = ממתינה לאישור המרכזת (היום באפור; אפשר להחליף יום או לבטל),
# pick = בחירת יום, assigned = פרטי השיבוץ (צינתוק, החלפת יום, ביטול).
STUDENT_STATUS: dict[MRStatus, tuple[str, str | None]] = {
    MRStatus.awaiting_eligibility: ("ממתינה לאישור המרכזת", "pending"),
    MRStatus.awaiting_session_choice: ("אפשר לבחור יום השלמה", "pick"),
    # אושרה אבל לא רשומה עד התשלום במזכירות (החלטה 1690): הכרטיס מציג הודעה בולטת עם המועד האחרון
    MRStatus.approved_unpaid: ("אושרה, ממתינה לתשלום במזכירות", "unpaid"),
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
            "request_reason": a.request_reason if a else None,
            "request_details": a.details if a else None, "request_note": a.note if a else None}
    if d.reason == DebtReason.postponement_approved:
        # C2 (#166): מבחן קודש שעבר להשלמה בגלל שרשרת החלפות, והשעות מאפשרות לעשות את שני המבחנים – אפשר לחזור
        from . import chain
        card["can_return_to_original"] = chain.can_return(db, d.student_id, d.event)
    last = max(d.requests, key=lambda r: r.id, default=None)
    if a is None and last is not None and last.status == MRStatus.eligibility_rejected \
            and last.note_visible_to_student:
        card["rejection_note"] = last.eligibility_note  # רק כשהמרכזת בחרה שהתלמידה תראה (ט29, החלטה 1240)
    if a and a.status in (MRStatus.placed, MRStatus.awaiting_eligibility, MRStatus.approved_unpaid) and a.slot:
        card["slot"] = {"id": a.slot.id, "date": a.slot.date.isoformat(), "time": fmt_time(a.slot.time),
                        "pending": a.status == MRStatus.awaiting_eligibility,
                        "unpaid": a.status == MRStatus.approved_unpaid}
    if a and a.status == MRStatus.approved_unpaid and a.payment_due_at is not None:
        due = a.payment_due_at.date()
        card["payment"] = {"due_date": due.isoformat(), "days_left": (due - today()).days}
    if a and a.status == MRStatus.placed and a.slot:
        card["call_date"] = voice_calls.planned_call_date(db, a)  # תזכורת טלפונית: לא בוחרות את המועד (M6)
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
            # בפעמון בלבד: בסיכום היומי הבקשה מופיעה פעם אחת, דרך הספק eligibility (החלטות 205, 1035, 1160)
            notify(db, coord, "eligibility_new", f"בקשת זכאות להשלמה: {student.full_name}", body=debt.event.title,
                   link="/coordinator/eligibility", channels=("in_app",),
                   group_key=f"elig-new-{coord.id}-{today().isoformat()}")
        out.append(mr)
    if by_secretary:
        notify(db, student, "makeup_request_by_secretary", "המזכירות פתחה בשמך בקשת השלמה",
               body=", ".join(d.event.title for d in debts), link="/me/makeups")
    return out


def _approvers(db: Session, debt: Debt) -> list[User]:
    """מרכזת המקצוע, ואם היא "לא זמינה" – גם כל שרשרת המחליפות (BR-04, החלטות 510, 1045)."""
    coord = subject_coordinator(db, debt)
    if coord is None:
        return []
    return [coord] + substitute_chain(db, coord.id)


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
            "request_reason": mr.request_reason, "details": mr.details, "note": mr.note, "see_me": mr.see_me_at is not None}


def _queue_loads(debt_path):
    """טעינה מקובצת של כל מה ש-queue_row ו-approval_mode קוראות לכל בקשה (FIX75, החלטה 1470)."""
    return (debt_path.selectinload(Debt.student).selectinload(Student.home_class),
            debt_path.selectinload(Debt.event), debt_path.selectinload(Debt.subject),
            debt_path.selectinload(Debt.requests))


def eligibility_queue(db: Session, subject_ids: set[int], owner_ids: set[int]) -> list[MakeupRequest]:
    """בקשות שממתינות לזכאות בתחום של המרכזת: המקצועות שלה, ובלי מקצוע – מבחנים שלה (BR-20).
    הסינון בשאילתה, והחובה, התלמידה, המבחן והניסיונות נטענים יחד (FIX75, החלטה 1470)."""
    debt = contains_eager(MakeupRequest.debt)
    return (db.query(MakeupRequest).join(MakeupRequest.debt).join(Event, Event.id == Debt.event_id)
            .filter(MakeupRequest.status == MRStatus.awaiting_eligibility,
                    or_(Debt.subject_id.in_(subject_ids),
                        and_(Debt.subject_id.is_(None), Event.owner_id.in_(owner_ids))))
            .options(debt, *_queue_loads(debt), selectinload(MakeupRequest.slot),
                     selectinload(MakeupRequest.opened_by))
            .order_by(MakeupRequest.created_at, MakeupRequest.id).all())


def eligibility_queue_for_secretary(db: Session, secretary: User | None = None) -> list[MakeupRequest]:
    """בקשות שממתינות לזכאות ושמרכזת המקצוע התירה למזכירות לאשר בשמה (R2, #241).
    secretary – רק של מרכזות ששויכו אליה (U5, #412)."""
    from ..security import secretary_serves, served_coordinator_ids
    served = served_coordinator_ids(db, secretary) if secretary is not None else None
    rows = (db.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.awaiting_eligibility)
            .order_by(MakeupRequest.created_at, MakeupRequest.id).all())
    out = []
    for mr in rows:
        coord = subject_coordinator(db, mr.debt)
        if coord is None or (secretary is not None and not secretary_serves(db, secretary, coord.id, served)):
            continue
        if secretary_allowed(db, coord, SECRETARY_ELIGIBILITY):
            out.append(mr)
    return out


def decide_eligibility(db: Session, mrs: list[MakeupRequest], actor: User, approve: bool, note: str | None, *,
                       show_note: bool = False, typed_by: User | None = None) -> None:
    """אישור מרוכז, או דחייה של בקשה אחת עם נימוק חובה (עסקי §7.1.3 #3).

    מאז M4 זה אישור בקשת ההשלמה עצמה (יום וסיבה): באישור – שובצה ליום שבחרה (makeup_placement.decide).
    """
    from .makeup_placement import decide
    decide(db, mrs, actor, approve, note, show_note=show_note, typed_by=typed_by)


# ---------------- 048: תזכורת ----------------

def run_eligibility_reminders(db: Session) -> dict:
    """המשימה makeups.eligibility_reminders (§6): בקשה שממתינה לזכאות X ימי לימודים או יותר
    (makeups.eligibility_reminder_days) נכנסת שוב לסיכום היומי של המרכזת, כתזכורת שדורשת טיפול.

    רצה רק ביום לימודים. אידמפוטנטית: תזכורת אחת לכל בקשה ונמענת (ref_type/ref_id). התזכורת חוזרת בכל
    סיכום עד שהמרכזת מחליטה (סימון "טופל" אוטומטי) או מסמנת "טופל" בעצמה (החלטה 144). לכן בכותרת מופיע תאריך הבקשה, ולא מספר ימים שקופא (החלטה 1201).
    """
    sd = SchoolDays(db)
    if not sd.is_school_day(today()):
        return {"reminded": 0, "skipped": "not_school_day"}
    days = app_settings.get("makeups.eligibility_reminder_days", db)
    n = 0
    # FIX75 (החלטה 1470): החובות, התלמידות, המבחנים והתזכורות הקיימות נטענים יחד, והמאשרות – פעם אחת לכל מרכזת
    due = [mr for mr in db.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.awaiting_eligibility)
           .options(*_queue_loads(selectinload(MakeupRequest.debt))).all()
           if sd.between(mr.created_at.date(), today()) >= days]
    sent: dict[tuple[int, int], Notification] = {}
    if due:
        for x in (db.query(Notification).filter(Notification.kind == "eligibility_reminder",
                                                Notification.ref_type == "makeup_request",
                                                Notification.ref_id.in_([mr.id for mr in due]))
                  .order_by(Notification.id)):
            sent.setdefault((x.user_id, x.ref_id), x)  # כמו first(): הוותיקה
    chains: dict[int, list[User]] = {}
    for mr in due:
        since = mr.created_at.date()
        d = mr.debt
        title = f"תזכורת: בקשת זכאות ממתינה מ{fmt_date(since)} – {d.student.full_name}"
        head = subject_coordinator(db, d)
        if head is None:
            continue
        if head.id not in chains:
            chains[head.id] = [head] + substitute_chain(db, head.id)  # כמו _approvers
        for coord in chains[head.id]:
            exists = sent.get((coord.id, mr.id))
            if exists:
                if exists.handled_at is None:
                    exists.title = title  # תזכורת פתוחה מלפני החלטה 1201, עם מספר ימים בכותרת
                continue
            notify(db, coord, "eligibility_reminder", title,
                   body=f"{d.event.title} · ניסיון {mr.attempt_no}", link="/coordinator/eligibility",
                   channels=("digest",), needs_action=True, ref_type="makeup_request", ref_id=mr.id,
                   action_label="לאישור זכאות")
            n += 1
    return {"reminded": n}


__all__ = ["ACTIVE_MR", "decide_eligibility", "duty_card", "eligibility_queue", "open_duties", "open_requests",
           "previous_attempts", "queue_row", "run_eligibility_reminders", "student_status"]
