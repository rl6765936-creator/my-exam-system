"""השלמות: חובות, בקשות, מועדים, שיבוץ, חריגות, תוצאות וצינתוק.

משימות 022–047. כל מעבר מצב עובר בפונקציה אחת שזורקת שגיאה על מעבר לא חוקי ורושמת היסטוריה.
"""
from __future__ import annotations

import calendar
import uuid
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from ..clock import now, today
from . import app_settings
from ..models import (
    AttStatus, Call, CallItem, CallPref, Debt, DebtReason, DebtStatus, Event, ExceptionRequest, GradStatus,
    MakeupRequest, MakeupSlot, MRResult, MRStatus, SlotChangeRequest, SlotStatus, Student, StudentStatus, User,
)
from ..models import ACTIVE_MR, OPEN_DEBT, InvalidMakeupTransition, can_transition_duty  # noqa: F401 (מיוצאים למודולים אחרים)
from ..security import bad
from . import bus
from .history import record
from .notify import notify, secretaries
from .util import ATT_LABEL, DEBT_REASON_LABEL, DEBT_STATUS_LABEL, MR_STATUS_LABEL, SLOT_STATUS_LABEL, fmt_date, fmt_time


# מכונות המצבים עצמן (טבלאות המעברים ו-@validates) נמצאות ב-models: DUTY_TRANSITIONS, REQUEST_TRANSITIONS,
# SESSION_TRANSITIONS. כאן – פונקציה אחת לכל ישות שמבצעת מעבר ורושמת אותו בהיסטוריה, באותה טרנזקציה.
# מעבר אסור זורק InvalidMakeupTransition לפני שמשהו נכתב (409 ב-API).
CLOSED_DEBT = frozenset({DebtStatus.closed_passed, DebtStatus.closed_manual, DebtStatus.cancelled})


def set_debt_status(db: Session, debt: Debt, new: DebtStatus, actor: User | None, reason: str | None = None,
                    details: dict | None = None) -> None:
    """המעבר היחיד של חובת השלמה (UML §10.4). סגירה וביטול שומרים מי סגרה ולמה.

    details – שדות נוספים לרשומת ההיסטוריה (למשל סוג הסגירה הידנית)."""
    old = debt.status
    debt.status = new  # @validates בודק את המעבר
    if new in CLOSED_DEBT:
        debt.closed_by_id = actor.id if actor else None
        if reason:
            debt.close_reason = reason
    record(db, "debt", debt.id, f"סטטוס חובה: {DEBT_STATUS_LABEL[new.value]}", actor=actor, old={"status": old},
           new={"status": new, **(details or {})}, reason=reason)
    db.flush()
    if new in CLOSED_DEBT:
        bus.publish(db, bus.DutyClosed(debt=debt, actor=actor))


def set_mr_status(db: Session, mr: MakeupRequest, new: MRStatus, actor: User | None, reason: str | None = None) -> None:
    """המעבר היחיד של בקשת השלמה (UML §10.5)."""
    old = mr.status
    mr.status = new  # @validates בודק את המעבר
    record(db, "makeup_request", mr.id, f"סטטוס בקשה: {MR_STATUS_LABEL[new.value]}", actor=actor,
           old={"status": old}, new={"status": new}, reason=reason)
    db.flush()  # autoflush כבוי: שאילתות אחרי המעבר (למשל ספירת מבחנים ביום) רואות את המצב החדש


def set_session_status(db: Session, slot: MakeupSlot, new: SlotStatus, actor: User | None,
                       reason: str | None = None) -> None:
    """המעבר היחיד של מועד השלמה (עסקי §10). "שונה" שוב על מועד שכבר שונה אינו מעבר ולא נרשם."""
    old = slot.status
    slot.status = new  # @validates בודק את המעבר
    if reason:
        slot.reason = reason
    if old != new:
        record(db, "slot", slot.id, f"סטטוס מועד: {SLOT_STATUS_LABEL[new.value]}", actor=actor,
               old={"status": old}, new={"status": new}, reason=reason)
    db.flush()


def shown_status(mr: MakeupRequest) -> MRStatus:
    """מה להציג ברשימת מועד: מי שלא הגיעה וחזרה לבחירת מועד מוצגת "לא הגיעה"."""
    if mr.status == MRStatus.awaiting_session_choice and mr.result == MRResult.no_show:
        return MRStatus.no_show
    return mr.status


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
    # חובה אחת לא מבוטלת לכל תלמידה ומבחן (§4.6). גם חובה שנסגרה חוסמת חובה כפולה.
    exists = db.query(Debt).filter(Debt.student_id == student.id, Debt.event_id == event.id,
                                   Debt.status != DebtStatus.cancelled).first()
    if exists:
        return None
    debt = Debt(student_id=student.id, event_id=event.id, reason=reason, subject_id=event.subject_id,
                specialization_id=(event.subject.specialization_id if event.subject else None)
                or (event.group_id if event.group_type.value == "specialization" else None),
                teacher_name=event.teacher_name, status=DebtStatus.open)
    db.add(debt)
    db.flush()
    record(db, "debt", debt.id, f"נוצרה חובה ({DEBT_REASON_LABEL[reason.value]})", actor=actor,
           new={"status": debt.status, "reason": reason})
    if reason == DebtReason.postponement_approved:
        # דחייה מאושרת: אפשר לבחור מועד מיד, בלי אישור זכאות (§5.6)
        mr = MakeupRequest(debt_id=debt.id, attempt_no=1, opened_by_id=actor.id if actor else None,
                           status=MRStatus.awaiting_session_choice, call_pref=default_call_pref())
        db.add(mr)
        db.flush()
        record(db, "makeup_request", mr.id, "נפתחה בקשה (דחייה מאושרת)", actor=actor, new={"status": mr.status})
        set_debt_status(db, debt, DebtStatus.in_progress, actor)
        notify(db, student, "debt_new", f"נפתחה לך השלמה ב{event.title} (דחייה מאושרת)",
               body="אפשר לבחור מועד השלמה עכשיו", link="/me/makeups", action_label="לבחירת מועד")
    else:
        notify(db, student, "debt_new", f"נוצרה לך חובת השלמה: {event.title}",
               body=f"המבחן מ-{fmt_date(event.date)}", link="/me/makeups", action_label="להגשת בקשה")
    return debt


def _att_status(r) -> AttStatus:
    """הסטטוס העסקי של תוצאת נוכחות במבחן המקורי (outcome של A1). המקום היחיד במודול ההשלמות שקורא אותו
    (החלטה 300). r.status הוא עמודת §4.5 (לא הוזן / הוזן / דחייה מאושרת), לא הסטטוס העסקי."""
    return AttStatus(r.outcome)


# סטטוס במבחן המקורי שמחייב השלמה, והעילה של החובה (עסקי §7.1.2)
OWING: dict[AttStatus, DebtReason] = {AttStatus.absent: DebtReason.absent, AttStatus.failed: DebtReason.failed}


def _cancel_dependents(db: Session, debt: Debt, actor: User | None, reason: str) -> None:
    """ביטול מדורג של מה שתלוי בחובה (BR-15, עסקי §7.1.2): הבקשה הפעילה (כולל שיבוץ או בחירת מועד),
    בקשת חריגה ובקשת שינוי שממתינות, והצינתוק. הבקשה נשארת עם המועד שלה לתיעוד, בסטטוס "בוטלה" (החלטה 302)."""
    for r in debt.requests:
        if r.status not in ACTIVE_MR:
            continue
        ex = pending_exception(db, r)
        if ex and ex.status == "pending":
            ex.status = "cancelled"
        for sc in db.query(SlotChangeRequest).filter_by(request_id=r.id, status="pending").all():
            sc.status = "cancelled"
        # נקודת ההרחבה לצינתוק (041–043): כל צינתוק מתוכנן של הבקשה מתבטל כאן (cancel_calls_for). מודול
        # אחר שצריך לדעת על הביטול מאזין ל-bus.DutyClosed, שנשלח גם בביטול (debt.status == cancelled) – החלטה 303
        cancel_calls_for(db, r)
        set_mr_status(db, r, MRStatus.cancelled, actor, reason)


def cancel_debt(db: Session, debt: Debt, actor: User | None, reason: str) -> None:
    """ביטול חובה וכל מה שתלוי בה, עם סיבת ביטול. התלמידה והמרכזת מקבלות התראה (024)."""
    _cancel_dependents(db, debt, actor, reason)
    set_debt_status(db, debt, DebtStatus.cancelled, actor, reason)
    notify(db, debt.student, "debt_cancelled", f"חובת ההשלמה ב{debt.event.title} בוטלה", body=reason, link="/me/makeups")
    coord = subject_coordinator(db, debt)
    if coord:
        notify(db, coord, "debt_cancelled", f"חובת השלמה בוטלה: {debt.student.full_name}, {debt.event.title}",
               body=reason, link="/coordinator/debts", channels=("digest",))


@bus.subscribe(bus.AttendanceListApproved)
def _on_list_approved(db: Session, ev: bus.AttendanceListApproved) -> None:
    """023: חובה פתוחה לכל "נעדרה" ו"לא עברה". אידמפוטנטי – create_debt לא יוצרת חובה כפולה."""
    for r in ev.results:
        reason = OWING.get(_att_status(r))
        if reason:
            create_debt(db, r.student, ev.event, reason, ev.actor)


def correction_reason(old: AttStatus, new: AttStatus) -> str:
    return f"תיקון סטטוס במבחן המקורי: {ATT_LABEL[old.value]} ← {ATT_LABEL[new.value]}"


@bus.subscribe(bus.AttendanceStatusCorrected)
def _on_attendance_corrected(db: Session, ev: bus.AttendanceStatusCorrected) -> None:
    """024: תיקון אחרי אישור הרשימה. כבר לא חייבת – ביטול החובה הפתוחה וכל מה שתלוי בה.
    עכשיו חייבת – חובה חדשה. נעדרה ↔ לא עברה – אותה חובה, רק העילה מתעדכנת (החלטה 301)."""
    event, result, actor = ev.event, ev.result, ev.actor
    old_status, new_status = AttStatus(ev.old_status), _att_status(result)
    old_reason, new_reason = OWING.get(old_status), OWING.get(new_status)
    why = correction_reason(old_status, new_status)
    open_duties = (db.query(Debt).filter(Debt.student_id == result.student_id, Debt.event_id == event.id,
                                         Debt.status.in_(list(OPEN_DEBT))).all())
    if old_reason and not new_reason:
        for debt in open_duties:
            cancel_debt(db, debt, actor, why)
    elif new_reason and not old_reason:
        created = create_debt(db, result.student, event, new_reason, actor)
        coord = subject_coordinator(db, created) if created else None
        if created and coord:
            notify(db, coord, "debt_new", f"נוצרה חובת השלמה: {created.student.full_name}, {event.title}",
                   body=why, link="/coordinator/debts", channels=("digest",))
    elif new_reason and old_reason and new_reason != old_reason:
        for debt in open_duties:
            if debt.reason in OWING.values():
                record(db, "debt", debt.id, f"עילת החובה עודכנה: {DEBT_REASON_LABEL[new_reason.value]}", actor=actor,
                       old={"reason": debt.reason}, new={"reason": new_reason}, reason=why)
                debt.reason = new_reason


# ---------------- סגירה ידנית (025) ----------------

# סוגי הנימוק לסגירה ידנית (עסקי §7.1.2: "פטור, עבודה חלופית"), ועוד טקסט חופשי – החלטה 304
CLOSE_KINDS: dict[str, str] = {"exemption": "פטור", "alternative_work": "עבודה חלופית", "other": "אחר"}


def close_manually(db: Session, debt: Debt, actor: User, reason: str | None, kind: str = "other") -> None:
    """המרכזת סוגרת חובה פתוחה עם נימוק חובה: פטור, עבודה חלופית (פירוט לא חובה) או טקסט חופשי.
    הנימוק נשמר ב-close_reason, הסוגרת ב-closed_by, והבקשה הפעילה וכל מה שתלוי בה מתבטלים."""
    if kind not in CLOSE_KINDS:
        bad("סוג סגירה לא מוכר")
    note = (reason or "").strip()
    if kind == "other" and not note:
        bad("נימוק הוא שדה חובה")
    # רק חובה פתוחה או בתהליך. can_transition_duty מתירה מעבר לאותו מצב (no-op), ולכן סגירה שנייה נבדקת כאן
    if debt.status not in OPEN_DEBT or not can_transition_duty(debt.status, DebtStatus.closed_manual):
        raise InvalidMakeupTransition("makeup_duty", debt.status, DebtStatus.closed_manual)
    text = note if kind == "other" else CLOSE_KINDS[kind] + (f": {note}" if note else "")
    _cancel_dependents(db, debt, actor, "החובה נסגרה ידנית")
    set_debt_status(db, debt, DebtStatus.closed_manual, actor, text, details={"close_kind": kind})


# ---------------- דוח חובות ותיקות (049) ----------------

def months_before(dt: datetime, months: int) -> datetime:
    """אותו רגע, months חודשים קלנדריים אחורה (31.5 פחות 3 חודשים = 28/29.2) – החלטה 306."""
    y, m = divmod(dt.year * 12 + dt.month - 1 - months, 12)
    m += 1
    return dt.replace(year=y, month=m, day=min(dt.day, calendar.monthrange(y, m)[1]))


def old_duty_cutoff(db: Session) -> tuple[int, datetime]:
    """חובה פתוחה שנוצרה לפני הרגע הזה נחשבת ותיקה (makeups.old_duty_months, ⏳ שאלה 25)."""
    months = app_settings.get("makeups.old_duty_months", db) or 0
    return months, months_before(now(), months)


# ---------------- בקשות (029, 030, 031) ----------------

def open_requests(db: Session, debts: list[Debt], actor: User) -> list[MakeupRequest]:
    """בקשה נפרדת (ניסיון חדש) לכל חובה. batch_id מקשר את הבקשות שנשלחו יחד (§4.6, עסקי §7.2.1 #4)."""
    out = []
    batch = str(uuid.uuid4())
    for debt in debts:
        if debt.status not in OPEN_DEBT:
            bad("החובה כבר סגורה")
        if active_request(debt):
            bad(f"יש כבר בקשה פעילה ל{debt.event.title}")
        max_attempts = app_settings.get("makeups.max_attempts", db)
        if max_attempts and len(debt.requests) >= max_attempts:
            bad("הגעת למספר הניסיונות המרבי")
        mr = MakeupRequest(debt_id=debt.id, attempt_no=len(debt.requests) + 1, opened_by_id=actor.id,
                           batch_id=batch, status=MRStatus.awaiting_eligibility, call_pref=default_call_pref())
        db.add(mr)
        db.flush()
        debt.requests.append(mr)
        if debt.status == DebtStatus.open:
            set_debt_status(db, debt, DebtStatus.in_progress, actor)
        record(db, "makeup_request", mr.id, "נפתחה בקשה", actor=actor, new={"status": mr.status})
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
        if mr.status != MRStatus.awaiting_eligibility:
            bad("הבקשה כבר טופלה")
        mr.eligibility_by_id = actor.id
        mr.eligibility_at = now()
        mr.eligibility_note = note
        if approve:
            set_mr_status(db, mr, MRStatus.awaiting_session_choice, actor)
            notify(db, mr.debt.student, "eligibility", f"הזכאות להשלמה ב{mr.debt.event.title} אושרה",
                   body="אפשר לבחור מועד", link="/me/makeups", action_label="לבחירת מועד")
        else:
            set_mr_status(db, mr, MRStatus.eligibility_rejected, actor, note)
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
                    MakeupRequest.status.in_([MRStatus.placed, MRStatus.awaiting_placement])).all())
    return [r for r in rows if r.id != exclude_mr]


def slot_examinees(db: Session, slot: MakeupSlot, statuses=(MRStatus.placed,)) -> list[MakeupRequest]:
    return db.query(MakeupRequest).filter(MakeupRequest.slot_id == slot.id, MakeupRequest.status.in_(list(statuses))).all()


def release_slot_assignments(db: Session, slot: MakeupSlot, actor: User, reason: str) -> None:
    for mr in slot_examinees(db, slot, (MRStatus.placed, MRStatus.awaiting_placement, MRStatus.awaiting_exception)):
        ex = pending_exception(db, mr)
        if ex and ex.status == "pending":
            ex.status = "cancelled"
        cancel_calls_for(db, mr)
        set_mr_status(db, mr, MRStatus.awaiting_session_choice, actor, reason)
        mr.slot_id = None
        notify(db, mr.debt.student, "slot_cancelled", f"מועד ההשלמה ב{mr.debt.event.title} בוטל",
               body=f"{reason}. אפשר לבחור מועד אחר", link="/me/makeups", action_label="לבחירת מועד")


# ---------------- בחירת מועד ושיבוץ (032–035) ----------------

def pick_slot(db: Session, mr: MakeupRequest, slot: MakeupSlot, actor: User) -> dict:
    if mr.status != MRStatus.awaiting_session_choice:
        bad("אפשר לבחור מועד רק אחרי אישור הזכאות")
    if not slot_matches(slot, mr.debt) or slot.status not in (SlotStatus.published, SlotStatus.changed):
        bad("המועד לא כולל את המבחן הזה")
    others = makeups_on_day(db, mr.debt.student_id, slot.date, exclude_mr=mr.id)
    exception = None
    # עד makeups.max_per_day מבחני השלמה ביום; מבחן נוסף דורש אישור חריגה (עסקי §7.1.4, BR-16)
    needs_exception = len(others) >= app_settings.get("makeups.max_per_day", db)
    mr.slot_id = slot.id
    set_mr_status(db, mr, MRStatus.awaiting_exception if needs_exception else MRStatus.awaiting_placement, actor)
    if needs_exception:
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
        set_mr_status(db, mr, MRStatus.awaiting_placement, actor, reason)
        slot = mr.slot
        for o in makeups_on_day(db, mr.debt.student_id, slot.date, exclude_mr=mr.id):
            c = subject_coordinator(db, o.debt)
            if c:
                notify(db, c, "exception_info", f"אושרה חריגה: {mr.debt.student.full_name} – שלושה מבחני השלמה ב-{fmt_date(slot.date)}",
                       channels=("digest",))
    else:
        set_mr_status(db, mr, MRStatus.awaiting_session_choice, actor, reason)
        mr.slot_id = None
        notify(db, mr.debt.student, "exception", f"לא אושר מבחן שלישי באותו יום ({mr.debt.event.title})",
               body="אפשר לבחור מועד אחר", link="/me/makeups", action_label="לבחירת מועד")


def approve_assignment(db: Session, mr: MakeupRequest, actor: User) -> None:
    if mr.status != MRStatus.awaiting_placement:
        bad("השיבוץ לא ממתין לאישור")
    mr.placement_approved_by_id = actor.id
    mr.placement_approved_at = now()
    set_mr_status(db, mr, MRStatus.placed, actor)
    slot = mr.slot
    notify(db, mr.debt.student, "assigned", f"שובצת להשלמה: {mr.debt.event.title}",
           body=f"{fmt_date(slot.date)} בשעה {fmt_time(slot.time)}", link="/me/makeups")
    schedule_call(db, mr)


def assignment_is_clean(db: Session, mr: MakeupRequest) -> bool:
    return mr.status == MRStatus.awaiting_placement and pending_exception(db, mr) is None


def request_slot_change(db: Session, mr: MakeupRequest, kind: str, reason: str, actor: User):
    from ..models import SlotChangeRequest
    if mr.status != MRStatus.placed:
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
            set_mr_status(db, mr, MRStatus.awaiting_session_choice, actor, r.reason)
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
    if mr.status != MRStatus.placed:
        bad("אפשר להזין תוצאה רק לנבחנת משובצת")
    debt = mr.debt
    slot = mr.slot
    mr.grade = grade
    if result in (r.value for r in MRResult):
        mr.result = MRResult(result)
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
        mr.no_show_reason = reason
        set_mr_status(db, mr, MRStatus.no_show, actor, reason)
        # הזכאות בתוקף: אותה בקשה חוזרת לבחירת מועד (§5.6, BR-17). התוצאה והסיבה נשמרות בבקשה ובהיסטוריה
        # session_id נשאר על המועד שהוחמץ עד שתבחר מועד חדש, כדי שיופיע בתוצאות המועד (החלטה 176)
        set_mr_status(db, mr, MRStatus.awaiting_session_choice, actor, "לא הגיעה – הזכאות בתוקף")
        notify(db, debt.student, "result", f"לא הגעת להשלמה ב{debt.event.title}",
               body="הזכאות שלך בתוקף. אפשר לבחור מועד חדש", link="/me/makeups", action_label="לבחירת מועד")
    else:
        bad("תוצאה לא מוכרת")
    cancel_calls_for(db, mr)
    bus.publish(db, bus.MakeupResultEntered(request=mr, result=result, actor=actor))
    if slot and not slot_examinees(db, slot):
        set_session_status(db, slot, SlotStatus.completed, actor)


# ---------------- צינתוק (041–043) ----------------

def default_call_pref() -> CallPref:
    if not app_settings.get("voice.enabled_by_default"):
        return CallPref.none
    timing = app_settings.get("voice.default_timing")  # אותם ערכים כמו voice_timing (§4.6)
    return CallPref(timing) if timing in {p.value for p in CallPref} - {"none"} else CallPref.one_day


def call_send_date(slot_date: date, pref: CallPref) -> tuple[date, bool]:
    if pref == CallPref.two_days:
        return slot_date - timedelta(days=2), False
    if pref == CallPref.morning:
        return slot_date, True
    return slot_date - timedelta(days=1), False


def schedule_call(db: Session, mr: MakeupRequest) -> None:
    if mr.status != MRStatus.placed or not mr.slot:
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
    """נקודת ההרחבה לביטול צינתוק כשחובה, בקשה או שיבוץ מתבטלים. צינתוק מתוכנן שלא נשאר בו פריט נמחק.
    הבדיקה אם נשאר פריט היא בשאילתה: call.items שכבר נטען בסשן (בלי autoflush) עדיין מכיל את הפריט שנמחק."""
    calls = set()
    for item in db.query(CallItem).filter(CallItem.request_id == mr.id, CallItem.cancelled.is_(False)).all():
        if item.call.status == "scheduled":
            calls.add(item.call)
            db.delete(item)
    db.flush()
    for call in calls:
        if not db.query(CallItem).filter(CallItem.call_id == call.id).count():
            db.delete(call)
        else:
            db.expire(call, ["items"])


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
