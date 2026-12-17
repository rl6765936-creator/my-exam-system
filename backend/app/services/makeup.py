"""השלמות: חובות, בקשות, מועדים, שיבוץ, חריגות, תוצאות וצינתוק.

משימות 022–047. כל מעבר מצב עובר בפונקציה אחת שזורקת שגיאה על מעבר לא חוקי ורושמת היסטוריה.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy.orm import Session

from ..clock import today
from . import app_settings
from ..models import (
    AttStatus, Call, CallItem, CallPref, Debt, DebtReason, DebtStatus, Event, ExceptionRequest, GradStatus,
    MakeupRequest, MakeupSlot, MRStatus, SlotStatus, Student, StudentStatus, User,
)
from ..security import bad
from . import bus
from .history import record
from .notify import notify, secretaries
from .util import fmt_date, fmt_time


class InvalidTransition(Exception):
    pass


DEBT_FLOW = {
    DebtStatus.open: {DebtStatus.in_progress, DebtStatus.closed_manual, DebtStatus.cancelled},
    DebtStatus.in_progress: {DebtStatus.open, DebtStatus.closed_passed, DebtStatus.closed_manual, DebtStatus.cancelled},
    DebtStatus.closed_passed: {DebtStatus.cancelled},
    DebtStatus.closed_manual: set(),
    DebtStatus.cancelled: set(),
}
MR_FLOW = {
    MRStatus.pending_eligibility: {MRStatus.rejected, MRStatus.eligible, MRStatus.cancelled},
    MRStatus.eligible: {MRStatus.pending_assignment, MRStatus.assigned, MRStatus.cancelled},
    MRStatus.pending_assignment: {MRStatus.assigned, MRStatus.eligible, MRStatus.cancelled},
    MRStatus.assigned: {MRStatus.passed, MRStatus.failed, MRStatus.no_show, MRStatus.eligible, MRStatus.cancelled},
    MRStatus.rejected: set(), MRStatus.passed: set(), MRStatus.failed: set(), MRStatus.no_show: set(),
    MRStatus.cancelled: set(),
}
ACTIVE_MR = {MRStatus.pending_eligibility, MRStatus.eligible, MRStatus.pending_assignment, MRStatus.assigned}
OPEN_DEBT = {DebtStatus.open, DebtStatus.in_progress}


def set_debt_status(db: Session, debt: Debt, new: DebtStatus, actor: User | None, reason: str | None = None) -> None:
    if new not in DEBT_FLOW[debt.status]:
        raise InvalidTransition(f"debt {debt.status.value} -> {new.value}")
    old = debt.status
    debt.status = new
    if reason:
        debt.close_reason = reason
    record(db, "debt", debt.id, f"סטטוס חובה: {new.value}", actor=actor, old={"status": old}, new={"status": new},
           reason=reason)
    if new in (DebtStatus.closed_passed, DebtStatus.closed_manual, DebtStatus.cancelled):
        bus.publish(db, bus.DutyClosed(debt=debt, actor=actor))


def set_mr_status(db: Session, mr: MakeupRequest, new: MRStatus, actor: User | None, reason: str | None = None) -> None:
    if new not in MR_FLOW[mr.status]:
        raise InvalidTransition(f"request {mr.status.value} -> {new.value}")
    old = mr.status
    mr.status = new
    record(db, "makeup_request", mr.id, f"סטטוס בקשה: {new.value}", actor=actor, old={"status": old},
           new={"status": new}, reason=reason)


def active_request(debt: Debt) -> MakeupRequest | None:
    for r in debt.requests:
        if r.status in ACTIVE_MR:
            return r
    return None


def subject_coordinator(db: Session, debt: Debt) -> User | None:
    if debt.subject and debt.subject.coordinator_id:
        return db.get(User, debt.subject.coordinator_id)
    return debt.event.owner if debt.event else None


# ---------------- יצירה וביטול אוטומטיים (023, 024, 100) ----------------

def create_debt(db: Session, student: Student, event: Event, reason: DebtReason, actor: User | None) -> Debt | None:
    exists = db.query(Debt).filter(Debt.student_id == student.id, Debt.event_id == event.id,
                                   Debt.status.in_(list(OPEN_DEBT))).first()
    if exists:
        return None
    debt = Debt(student_id=student.id, event_id=event.id, reason=reason, subject_id=event.subject_id,
                specialization_id=(event.subject.specialization_id if event.subject else None)
                or (event.group_id if event.group_type.value == "specialization" else None),
                teacher_name=event.teacher_name, status=DebtStatus.open)
    db.add(debt)
    db.flush()
    record(db, "debt", debt.id, f"נוצרה חובה ({reason.value})", actor=actor)
    if reason == DebtReason.postponed:
        # דחייה מאושרת: אפשר לבחור מועד מיד, בלי אישור זכאות
        mr = MakeupRequest(debt_id=debt.id, attempt_no=1, opened_by_id=actor.id if actor else None,
                           status=MRStatus.eligible, call_pref=default_call_pref())
        db.add(mr)
        debt.status = DebtStatus.in_progress
        db.flush()
        notify(db, student, "debt_new", f"נפתחה לך השלמה ב{event.title} (דחייה מאושרת)",
               body="אפשר לבחור מועד השלמה עכשיו", link="/me/makeups", action_label="לבחירת מועד")
    else:
        notify(db, student, "debt_new", f"נוצרה לך חובת השלמה: {event.title}",
               body=f"המבחן מ-{fmt_date(event.date)}", link="/me/makeups", action_label="להגשת בקשה")
    return debt


def cancel_debt(db: Session, debt: Debt, actor: User | None, reason: str) -> None:
    """ביטול חובה וכל מה שתלוי בה: בקשה פעילה, שיבוץ וצינתוק (נקודת ההרחבה: cancel_calls_for)."""
    for r in debt.requests:
        if r.status in ACTIVE_MR:
            set_mr_status(db, r, MRStatus.cancelled, actor, reason)
            cancel_calls_for(db, r)
    set_debt_status(db, debt, DebtStatus.cancelled, actor, reason)
    notify(db, debt.student, "debt_cancelled", f"חובת ההשלמה ב{debt.event.title} בוטלה", body=reason, link="/me/makeups")
    coord = subject_coordinator(db, debt)
    if coord:
        notify(db, coord, "debt_cancelled", f"חובת השלמה בוטלה: {debt.student.full_name}, {debt.event.title}",
               body=reason, channels=("digest",))


@bus.subscribe(bus.AttendanceListApproved)
def _on_list_approved(db: Session, ev: bus.AttendanceListApproved) -> None:
    event, actor = ev.event, ev.actor
    for r in ev.results:
        if r.outcome == AttStatus.absent:
            create_debt(db, r.student, event, DebtReason.absent, actor)
        elif r.outcome == AttStatus.failed:
            create_debt(db, r.student, event, DebtReason.failed, actor)


@bus.subscribe(bus.AttendanceStatusCorrected)
def _on_attendance_corrected(db: Session, ev: bus.AttendanceStatusCorrected) -> None:
    event, result, old_status, actor = ev.event, ev.result, ev.old_status, ev.actor
    owes_old = old_status in (AttStatus.absent, AttStatus.failed)
    owes_new = result.outcome in (AttStatus.absent, AttStatus.failed)
    if owes_old and not owes_new:
        for debt in db.query(Debt).filter(Debt.student_id == result.student_id, Debt.event_id == event.id,
                                          Debt.status.in_(list(OPEN_DEBT))).all():
            cancel_debt(db, debt, actor, "תיקון סטטוס במבחן המקורי")
    elif owes_new and not owes_old:
        create_debt(db, result.student, event,
                    DebtReason.absent if result.outcome == AttStatus.absent else DebtReason.failed, actor)


# ---------------- סגירה ידנית (025) ----------------

def close_manually(db: Session, debt: Debt, actor: User, reason: str) -> None:
    if not (reason or "").strip():
        bad("נימוק הוא שדה חובה")
    for r in debt.requests:
        if r.status in ACTIVE_MR:
            set_mr_status(db, r, MRStatus.cancelled, actor, "החובה נסגרה ידנית")
            cancel_calls_for(db, r)
    set_debt_status(db, debt, DebtStatus.closed_manual, actor, reason)


# ---------------- בקשות (029, 030, 031) ----------------

def open_requests(db: Session, debts: list[Debt], actor: User) -> list[MakeupRequest]:
    out = []
    for debt in debts:
        if debt.status not in OPEN_DEBT:
            bad("החובה כבר סגורה")
        if active_request(debt):
            bad(f"יש כבר בקשה פעילה ל{debt.event.title}")
        max_attempts = app_settings.get("makeups.max_attempts", db)
        if max_attempts and len(debt.requests) >= max_attempts:
            bad("הגעת למספר הניסיונות המרבי")
        mr = MakeupRequest(debt_id=debt.id, attempt_no=len(debt.requests) + 1, opened_by_id=actor.id,
                           status=MRStatus.pending_eligibility, call_pref=default_call_pref())
        db.add(mr)
        db.flush()
        debt.requests.append(mr)
        if debt.status == DebtStatus.open:
            set_debt_status(db, debt, DebtStatus.in_progress, actor)
        record(db, "makeup_request", mr.id, "נפתחה בקשה", actor=actor)
        coord = subject_coordinator(db, debt)
        if coord:
            notify(db, coord, "eligibility_new", f"בקשת זכאות להשלמה: {debt.student.full_name}", body=debt.event.title,
                   link="/", channels=("in_app",), group_key=f"elig-new-{coord.id}-{today().isoformat()}")
        out.append(mr)
    return out


def decide_eligibility(db: Session, mrs: list[MakeupRequest], actor: User, approve: bool, note: str | None) -> None:
    if not approve and not (note or "").strip():
        bad("דחייה מחייבת נימוק")
    for mr in mrs:
        if mr.status != MRStatus.pending_eligibility:
            bad("הבקשה כבר טופלה")
        mr.eligibility_by_id = actor.id
        mr.eligibility_note = note
        if approve:
            set_mr_status(db, mr, MRStatus.eligible, actor)
            notify(db, mr.debt.student, "eligibility", f"הזכאות להשלמה ב{mr.debt.event.title} אושרה",
                   body="אפשר לבחור מועד", link="/me/makeups", action_label="לבחירת מועד")
        else:
            set_mr_status(db, mr, MRStatus.rejected, actor, note)
            if mr.debt.status == DebtStatus.in_progress:
                set_debt_status(db, mr.debt, DebtStatus.open, actor)
            # הנימוק נשמר במערכת אבל לא מוצג לתלמידה
            notify(db, mr.debt.student, "eligibility", f"בקשת ההשלמה ב{mr.debt.event.title} לא אושרה",
                   body="לפרטים אפשר לפנות למזכירות", link="/me/makeups")


# ---------------- מועדים (026, 027) ----------------

def slot_matches(slot: MakeupSlot, debt: Debt) -> bool:
    return any(e.id == debt.event_id for e in slot.events) or (
        debt.subject_id is not None and any(s.id == debt.subject_id for s in slot.subjects))


def slots_for(db: Session, debt: Debt) -> list[MakeupSlot]:
    slots = db.query(MakeupSlot).filter(MakeupSlot.status.in_([SlotStatus.published, SlotStatus.changed]),
                                        MakeupSlot.date > today()).order_by(MakeupSlot.date).all()
    return [s for s in slots if slot_matches(s, debt)]


def makeups_on_day(db: Session, student_id: int, d: date, exclude_mr: int | None = None) -> list[MakeupRequest]:
    rows = (db.query(MakeupRequest).join(Debt, Debt.id == MakeupRequest.debt_id)
            .join(MakeupSlot, MakeupSlot.id == MakeupRequest.slot_id)
            .filter(Debt.student_id == student_id, MakeupSlot.date == d,
                    MakeupRequest.status.in_([MRStatus.assigned, MRStatus.pending_assignment])).all())
    return [r for r in rows if r.id != exclude_mr]


def slot_examinees(db: Session, slot: MakeupSlot, statuses=(MRStatus.assigned,)) -> list[MakeupRequest]:
    return db.query(MakeupRequest).filter(MakeupRequest.slot_id == slot.id, MakeupRequest.status.in_(list(statuses))).all()


def release_slot_assignments(db: Session, slot: MakeupSlot, actor: User, reason: str) -> None:
    for mr in slot_examinees(db, slot, (MRStatus.assigned, MRStatus.pending_assignment)):
        cancel_calls_for(db, mr)
        set_mr_status(db, mr, MRStatus.eligible, actor, reason)
        mr.slot_id = None
        notify(db, mr.debt.student, "slot_cancelled", f"מועד ההשלמה ב{mr.debt.event.title} בוטל",
               body=f"{reason}. אפשר לבחור מועד אחר", link="/me/makeups", action_label="לבחירת מועד")


# ---------------- בחירת מועד ושיבוץ (032–035) ----------------

def pick_slot(db: Session, mr: MakeupRequest, slot: MakeupSlot, actor: User) -> dict:
    if mr.status != MRStatus.eligible:
        bad("אפשר לבחור מועד רק אחרי אישור הזכאות")
    if not slot_matches(slot, mr.debt) or slot.status not in (SlotStatus.published, SlotStatus.changed):
        bad("המועד לא כולל את המבחן הזה")
    mr.slot_id = slot.id
    set_mr_status(db, mr, MRStatus.pending_assignment, actor)
    others = makeups_on_day(db, mr.debt.student_id, slot.date, exclude_mr=mr.id)
    exception = None
    # עד makeups.max_per_day מבחני השלמה ביום; מבחן נוסף דורש אישור חריגה (עסקי §7.1.4)
    if len(others) >= app_settings.get("makeups.max_per_day", db):
        coord = subject_coordinator(db, mr.debt)
        exception = ExceptionRequest(request_id=mr.id, approver_id=coord.id if coord else None)
        db.add(exception)
        db.flush()
        if coord:
            notify(db, coord, "exception", f"בקשת חריגה: מבחן השלמה שלישי ביום – {mr.debt.student.full_name}",
                   body=f"{fmt_date(slot.date)}: " + ", ".join(o.debt.event.title for o in others), link="/",
                   ref_type="exception", ref_id=exception.id)
        for o in others:
            c = subject_coordinator(db, o.debt)
            if c:
                notify(db, c, "exception_info", f"{mr.debt.student.full_name} ביקשה מבחן השלמה שלישי ב-{fmt_date(slot.date)}",
                       body=f"כולל {o.debt.event.title}", channels=("digest",))
    return {"exception": exception is not None}


def pending_exception(db: Session, mr: MakeupRequest) -> ExceptionRequest | None:
    return db.query(ExceptionRequest).filter(ExceptionRequest.request_id == mr.id).order_by(ExceptionRequest.id.desc()).first()


def decide_exception(db: Session, ex: ExceptionRequest, actor: User, approve: bool, reason: str | None) -> None:
    if ex.status != "pending":
        bad("כבר טופל")
    if not approve and not (reason or "").strip():
        bad("דחייה מחייבת נימוק")
    ex.status = "approved" if approve else "rejected"
    ex.reason = reason
    mr = ex.request
    record(db, "makeup_request", mr.id, "חריגה " + ("אושרה" if approve else "נדחתה"), actor=actor, reason=reason,
           approver=actor)
    if approve:
        slot = mr.slot
        for o in makeups_on_day(db, mr.debt.student_id, slot.date, exclude_mr=mr.id):
            c = subject_coordinator(db, o.debt)
            if c:
                notify(db, c, "exception_info", f"אושרה חריגה: {mr.debt.student.full_name} – שלושה מבחני השלמה ב-{fmt_date(slot.date)}",
                       channels=("digest",))
    else:
        set_mr_status(db, mr, MRStatus.eligible, actor, reason)
        mr.slot_id = None
        notify(db, mr.debt.student, "exception", f"לא אושר מבחן שלישי באותו יום ({mr.debt.event.title})",
               body="אפשר לבחור מועד אחר", link="/me/makeups", action_label="לבחירת מועד")


def approve_assignment(db: Session, mr: MakeupRequest, actor: User) -> None:
    if mr.status != MRStatus.pending_assignment:
        bad("השיבוץ לא ממתין לאישור")
    ex = pending_exception(db, mr)
    if ex and ex.status != "approved":
        bad("השיבוץ דורש קודם אישור חריגה של המרכזת")
    mr.assignment_approved_by_id = actor.id
    set_mr_status(db, mr, MRStatus.assigned, actor)
    slot = mr.slot
    notify(db, mr.debt.student, "assigned", f"שובצת להשלמה: {mr.debt.event.title}",
           body=f"{fmt_date(slot.date)} בשעה {fmt_time(slot.time)}", link="/me/makeups")
    schedule_call(db, mr)


def assignment_is_clean(db: Session, mr: MakeupRequest) -> bool:
    return pending_exception(db, mr) is None


def request_slot_change(db: Session, mr: MakeupRequest, kind: str, reason: str, actor: User):
    from ..models import SlotChangeRequest
    if mr.status != MRStatus.assigned:
        bad("אפשר לבקש שינוי רק לשיבוץ קיים")
    if not (reason or "").strip():
        bad("סיבה היא שדה חובה")
    if (mr.slot.date - today()).days < 1:
        bad("אפשר לבקש שינוי או ביטול עד יום לפני המבחן")
    if db.query(SlotChangeRequest).filter_by(request_id=mr.id, status="pending").first():
        bad("כבר יש בקשה ממתינה")
    r = SlotChangeRequest(request_id=mr.id, kind=kind, reason=reason)
    db.add(r)
    db.flush()
    for s in secretaries(db):
        notify(db, s, "slot_change_request", f"בקשת {'שינוי' if kind == 'change' else 'ביטול'} שיבוץ: {mr.debt.student.full_name}",
               body=mr.debt.event.title, link="/secretary/today")
    return r


def decide_slot_change(db: Session, r, actor: User, approve: bool) -> None:
    if r.status != "pending":
        bad("כבר טופל")
    r.status = "approved" if approve else "rejected"
    r.decided_by_id = actor.id
    mr = r.request
    if approve:
        cancel_calls_for(db, mr)
        if r.kind == "change":
            set_mr_status(db, mr, MRStatus.eligible, actor, r.reason)
            mr.slot_id = None
            notify(db, mr.debt.student, "slot_change", "בקשת השינוי אושרה", body="אפשר לבחור מועד חדש",
                   link="/me/makeups", action_label="לבחירת מועד")
        else:
            set_mr_status(db, mr, MRStatus.cancelled, actor, r.reason)
            if mr.debt.status == DebtStatus.in_progress:
                set_debt_status(db, mr.debt, DebtStatus.open, actor)
            notify(db, mr.debt.student, "slot_change", "בקשת הביטול אושרה", body=mr.debt.event.title, link="/me/makeups")
    else:
        notify(db, mr.debt.student, "slot_change", "בקשת השינוי או הביטול לא אושרה",
               body="השיבוץ נשאר כמו שהיה", link="/me/makeups")


# ---------------- תוצאות (038–040) ----------------

def set_result(db: Session, mr: MakeupRequest, result: str, actor: User, reason: str | None = None,
               grade: float | None = None) -> None:
    """פונקציה אחת להזנה ידנית ולייבוא: passed / failed / no_show."""
    if mr.status != MRStatus.assigned:
        bad("אפשר להזין תוצאה רק לנבחנת משובצת")
    debt = mr.debt
    mr.grade = grade
    if result == "passed":
        set_mr_status(db, mr, MRStatus.passed, actor)
        set_debt_status(db, debt, DebtStatus.closed_passed, actor)
        notify(db, debt.student, "result", f"עברת את ההשלמה ב{debt.event.title}", link="/me/makeups")
    elif result == "failed":
        set_mr_status(db, mr, MRStatus.failed, actor)
        set_debt_status(db, debt, DebtStatus.open, actor)
        notify(db, debt.student, "result", f"לא עברת את ההשלמה ב{debt.event.title}",
               body="אפשר להגיש בקשה חדשה", link=f"/me/makeups?renew={debt.id}", action_label="הגישי בקשה חדשה")
    elif result == "no_show":
        if not (reason or "").strip():
            bad("יש לציין סיבה לאי-הגעה")
        mr.result_note = reason
        set_mr_status(db, mr, MRStatus.no_show, actor, reason)
        # הזכאות בתוקף: ניסיון חדש שממשיך ישר לבחירת מועד
        nmr = MakeupRequest(debt_id=debt.id, attempt_no=len(debt.requests) + 1, opened_by_id=actor.id,
                            status=MRStatus.eligible, call_pref=mr.call_pref, eligibility_note="זכאות בתוקף מהניסיון הקודם")
        db.add(nmr)
        db.flush()
        notify(db, debt.student, "result", f"לא הגעת להשלמה ב{debt.event.title}",
               body="הזכאות שלך בתוקף. אפשר לבחור מועד חדש", link="/me/makeups", action_label="לבחירת מועד")
    else:
        bad("תוצאה לא מוכרת")
    cancel_calls_for(db, mr)
    bus.publish(db, bus.MakeupResultEntered(request=mr, result=result, actor=actor))
    slot = mr.slot
    if slot and not slot_examinees(db, slot):
        slot.status = SlotStatus.done


# ---------------- צינתוק (041–043) ----------------

# ערכי voice.default_timing (אפיון טכנולוגי §4.6) מול CallPref
_TIMING = {"2_days": CallPref.two_days, "1_day": CallPref.one_day, "morning": CallPref.morning}


def default_call_pref() -> CallPref:
    if not app_settings.get("voice.enabled_by_default"):
        return CallPref.none
    return _TIMING.get(app_settings.get("voice.default_timing"), CallPref.one_day)


def call_send_date(slot_date: date, pref: CallPref) -> tuple[date, bool]:
    if pref == CallPref.two_days:
        return slot_date - timedelta(days=2), False
    if pref == CallPref.morning:
        return slot_date, True
    return slot_date - timedelta(days=1), False


def schedule_call(db: Session, mr: MakeupRequest) -> None:
    if mr.status != MRStatus.assigned or not mr.slot:
        return
    pref = mr.call_pref
    student = mr.debt.student
    if student.status == StudentStatus.graduate:
        pref = CallPref.one_day  # בוגרת: צינתוק יום לפני
    if pref == CallPref.none:
        return
    send, morning = call_send_date(mr.slot.date, pref)
    call = db.query(Call).filter_by(student_id=student.id, send_date=send, send_morning=morning,
                                    status="scheduled").first()
    if call is None:
        call = Call(student_id=student.id, send_date=send, send_morning=morning)
        db.add(call)
        db.flush()
    call.items.append(CallItem(request_id=mr.id))


def cancel_calls_for(db: Session, mr: MakeupRequest) -> None:
    """נקודת ההרחבה לביטול צינתוק כשחובה, בקשה או שיבוץ מתבטלים."""
    for item in db.query(CallItem).filter(CallItem.request_id == mr.id, CallItem.cancelled.is_(False)).all():
        if item.call.status == "scheduled":
            db.delete(item)
    db.flush()
    for call in db.query(Call).filter(Call.status == "scheduled").all():
        if not call.items:
            db.delete(call)


def set_call_pref(db: Session, mr: MakeupRequest, pref: CallPref) -> None:
    mr.call_pref = pref
    cancel_calls_for(db, mr)
    schedule_call(db, mr)


def call_text(call: Call) -> str:
    parts = []
    for it in call.items:
        if not it.cancelled:
            mr = it.request
            parts.append(f"{mr.debt.event.title} ב-{fmt_date(mr.slot.date)} בשעה {fmt_time(mr.slot.time)}")
    return "תזכורת למבחן השלמה: " + "; ".join(parts)


def run_calls(db: Session) -> dict:
    """יום לפני השליחה: הודעה למרכזת. ביום השליחה: שיחה אחת לכל תלמידה (גם כשיש שני מבחנים)."""
    from .notify import place_call
    notified = sent = failed = 0
    tomorrow = today() + timedelta(days=1)
    for call in db.query(Call).filter(Call.status == "scheduled", Call.send_date == tomorrow,
                                      Call.coordinator_notified.is_(False)).all():
        for it in call.items:
            coord = subject_coordinator(db, it.request.debt)
            if coord:
                notify(db, coord, "call_tomorrow", f"צינתוק יוצא מחר: {call.student.full_name}",
                       body=f"{it.request.debt.event.title}, מועד ההשלמה {fmt_date(it.request.slot.date)}",
                       link="/coordinator/calls", channels=("digest",))
        call.coordinator_notified = True
        notified += 1
    for call in db.query(Call).filter(Call.status == "scheduled", Call.send_date <= today()).all():
        live = [i for i in call.items if not i.cancelled]
        if not live:
            call.status = "cancelled"
            continue
        status = place_call(db, call.student.phone, call_text(call), ref=f"call-{call.id}",
                            student_id=call.student_id)
        # כישלון אחרי ניסיון חוזר: failed, והמזכירות כבר קיבלו התראה (אפיון טכנולוגי §5.7)
        if status == "failed":
            call.status = "failed"
            failed += 1
        else:
            call.status = "sent"
            sent += 1
    db.commit()
    return {"notified": notified, "sent": sent, "failed": failed}


def cancel_call_item(db: Session, item: CallItem, actor: User) -> None:
    """המרכזת מבטלת לפי מבחן. השיחה נשלחת אם נשאר בה מבחן אחד לפחות. לא מודיעים לתלמידה."""
    item.cancelled = True
    item.cancelled_by_id = actor.id
    record(db, "call", item.call_id, "ביטול צינתוק", actor=actor, new={"request_id": item.request_id})
    if all(i.cancelled for i in item.call.items):
        item.call.status = "cancelled"


# ---------------- בוגרות: תעודה (047) ----------------

@bus.subscribe(bus.DutyClosed)
def _on_debt_closed(db: Session, ev: bus.DutyClosed) -> None:
    st = ev.debt.student
    if st.status != StudentStatus.graduate or st.grad_status != GradStatus.no_cert:
        return
    still = db.query(Debt).filter(Debt.student_id == st.id, Debt.status.in_(list(OPEN_DEBT))).count()
    if still == 0:
        st.grad_status = GradStatus.waiting_cert
        record(db, "student", st.id, "ממתינה לתעודה")
        for s in secretaries(db):
            notify(db, s, "grad_done", f"כל החובות של {st.full_name} נסגרו – ממתינה לתעודה", link="/secretary/graduates")
