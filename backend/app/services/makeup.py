"""השלמות: חובות, בקשות, מועדים, שיבוץ, חריגות, תוצאות וצינתוק.

משימות 022–047. כל מעבר מצב עובר בפונקציה אחת שזורקת שגיאה על מעבר לא חוקי ורושמת היסטוריה.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from ..clock import now, today
from . import app_settings
from ..models import (
    AttStatus, Debt, DebtReason, DebtStatus, Event, GradStatus,
    MakeupRequest, MakeupSlot, MRResult, MRStatus, SlotChangeRequest, SlotStatus, Student, StudentStatus, User,
)
from ..models import ACTIVE_MR, OPEN_DEBT, InvalidMakeupTransition, can_transition_duty  # noqa: F401 (מיוצאים למודולים אחרים)
from ..security import bad
from . import bus
from .history import record
from .notify import mark_handled, notify, secretaries
from .voice_calls import call_send_date, cancel_calls_for, default_call_pref, schedule_call  # noqa: F401 (מיוצאים למודולים אחרים)
from .util import ATT_LABEL, DEBT_REASON_LABEL, DEBT_STATUS_LABEL, MR_STATUS_LABEL, SLOT_STATUS_LABEL, fmt_date


# מכונות המצבים עצמן (טבלאות המעברים ו-@validates) נמצאות ב-models: DUTY_TRANSITIONS, REQUEST_TRANSITIONS,
# SESSION_TRANSITIONS. כאן – פונקציה אחת לכל ישות שמבצעת מעבר ורושמת אותו בהיסטוריה, באותה טרנזקציה.
# מעבר אסור זורק InvalidMakeupTransition לפני שמשהו נכתב (409 ב-API).
CLOSED_DEBT = frozenset({DebtStatus.closed_passed, DebtStatus.closed_manual, DebtStatus.cancelled})


def set_debt_status(db: Session, debt: Debt, new: DebtStatus, actor: User | None, reason: str | None = None,
                    details: dict | None = None, typed_by: User | None = None) -> None:
    """המעבר היחיד של חובת השלמה (UML §10.4). סגירה וביטול שומרים מי סגרה ולמה.

    details – שדות נוספים לרשומת ההיסטוריה (למשל סוג הסגירה הידנית).
    typed_by – מזכירה שפעלה בשם המרכזת `actor` (R2, #241)."""
    old = debt.status
    debt.status = new  # @validates בודק את המעבר
    if new in CLOSED_DEBT:
        debt.closed_by_id = actor.id if actor else None
        if reason:
            debt.close_reason = reason
    record(db, "debt", debt.id, f"סטטוס חובה: {DEBT_STATUS_LABEL[new.value]}", actor=actor, old={"status": old},
           new={"status": new, **(details or {})}, reason=reason, typed_by=typed_by)
    db.flush()
    if new == DebtStatus.in_progress or new in CLOSED_DEBT:
        # נפתחה בקשה חדשה לחובה, או שהחובה נסגרה או בוטלה: "לא עברת" / "לא הגעת" טופלו (החלטה 1033)
        close_result_alerts(db, debt.requests, actor)
    if new in CLOSED_DEBT:
        bus.publish(db, bus.DutyClosed(debt=debt, actor=actor))


def set_mr_status(db: Session, mr: MakeupRequest, new: MRStatus, actor: User | None, reason: str | None = None,
                  typed_by: User | None = None) -> None:
    """המעבר היחיד של בקשת השלמה (UML §10.5). typed_by – מזכירה שפעלה בשם המרכזת `actor` (R2, #241)."""
    old = mr.status
    mr.status = new  # @validates בודק את המעבר
    record(db, "makeup_request", mr.id, f"סטטוס בקשה: {MR_STATUS_LABEL[new.value]}", actor=actor,
           typed_by=typed_by, old={"status": old}, new={"status": new}, reason=reason)
    db.flush()  # autoflush כבוי: שאילתות אחרי המעבר (למשל ספירת מבחנים ביום) רואות את המצב החדש
    if old == MRStatus.awaiting_session_choice and new != old:
        # אחרי "לא הגעת": התלמידה בחרה יום (או שהבקשה בוטלה), וההתראה טופלה (החלטה 1033)
        close_result_alerts(db, [mr], actor)
    if old == MRStatus.placed and new != old:
        complete_if_empty(db, mr.slot, actor)


def close_result_alerts(db: Session, mrs, actor: User | None) -> None:
    """מסמנת "טופל" את ההתראות "לא עברת" / "לא הגעת" (דורשות טיפול) של הבקשות (החלטות 144, 1033)."""
    for r in mrs:
        mark_handled(db, "makeup_request", r.id, actor, kind="result")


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


def complete_if_empty(db: Session, slot: MakeupSlot | None, actor: User | None) -> None:
    """מועד "התקיים – ממתין לתוצאות" שלא נשארה בו אף נבחנת משובצת עובר ל"הושלם": אין לו יותר תוצאה להזין
    (החלטות 175, 1330). למשל: הנבחנת האחרונה בוטלה בסגירה ידנית של החובה או בתיקון נוכחות."""
    if slot is not None and slot.status == SlotStatus.held and not slot_examinees(db, slot):
        set_session_status(db, slot, SlotStatus.completed, actor)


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

def create_debt(db: Session, student: Student, event: Event, reason: DebtReason, actor: User | None,
                notify_student: bool = True) -> Debt | None:
    """notify_student=False: מי שקוראת שולחת לתלמידה הודעה משלה על אותו דבר (למשל השלמת קודש בשרשרת,
    החלטה 1034), ולכן לא נשלחת גם "נפתחה לך השלמה"."""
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
        if notify_student:
            notify(db, student, "debt_new", f"נפתחה לך השלמה ב{event.title} (דחייה מאושרת)",
                   body="אפשר לבחור מועד השלמה עכשיו", link="/me/makeups", action_label="לבחירת מועד")
    elif reason != DebtReason.failed and notify_student:
        # "לא עברה": ההודעה לתלמידה יוצאת מהשיבוץ האוטומטי (makeup_placement, החלטה 318)
        notify(db, student, "debt_new", f"נוצרה לך חובת השלמה: {event.title}",
               body=f"המבחן מ-{fmt_date(event.date)}", link="/me/makeups", action_label="לבקשת השלמה")
    bus.publish(db, bus.DutyCreated(debt=debt, actor=actor))
    return debt


def _att_status(r) -> AttStatus:
    """הסטטוס העסקי של תוצאת נוכחות במבחן המקורי (outcome של A1). המקום היחיד במודול ההשלמות שקורא אותו
    (החלטה 300). r.status הוא עמודת §4.5 (לא הוזן / הוזן / דחייה מאושרת), לא הסטטוס העסקי."""
    return AttStatus(r.outcome)


# סטטוס במבחן המקורי שמחייב השלמה, והעילה של החובה (עסקי §7.1.2)
OWING: dict[AttStatus, DebtReason] = {AttStatus.absent: DebtReason.absent, AttStatus.failed: DebtReason.failed}


def _cancel_dependents(db: Session, debt: Debt, actor: User | None, reason: str) -> None:
    """ביטול מדורג של מה שתלוי בחובה (BR-15, עסקי §7.1.2): הבקשה הפעילה (כולל שיבוץ או בחירת מועד),
    בקשת החלפה או ביטול שממתינה, והצינתוק. הבקשה נשארת עם המועד שלה לתיעוד, בסטטוס "בוטלה" (החלטה 302)."""
    for r in debt.requests:
        if r.status not in ACTIVE_MR:
            continue
        for sc in db.query(SlotChangeRequest).filter_by(request_id=r.id, status="pending").all():
            sc.status = "cancelled"
        # נקודת ההרחבה לצינתוק (041–043): כל צינתוק מתוכנן של הבקשה מתבטל כאן (cancel_calls_for). מודול
        # אחר שצריך לדעת על הביטול מאזין ל-bus.DutyClosed, שנשלח גם בביטול (debt.status == cancelled) – החלטה 303
        cancel_calls_for(db, r)
        set_mr_status(db, r, MRStatus.cancelled, actor, reason)
        # תזכורת זכאות שעוד פתוחה – הטיפול הסתיים, והיא לא תחזור בסיכום היומי (החלטות 144, 970)
        mark_handled(db, "makeup_request", r.id, actor, kind="eligibility_reminder")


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
    """024: כל שינוי בנוכחות או בתוצאה (U1: גם לפני רשימת מי שלא עברה – "נעדרה" בתוקף מיד). כבר לא חייבת – ביטול החובה הפתוחה וכל מה שתלוי בה.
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
        # U1: הזנה ראשונה של "נעדרה" (מ"טרם הוזן") היא לא תיקון – המרכזת לא מקבלת עליה הודעה
        if created and coord and old_status != AttStatus.not_entered:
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


# ---------------- בקשות וזכאות (029–031) ----------------
# פתיחת בקשה ואישור זכאות: services/makeup_requests.py. השמות כאן נשארים לקוד קיים ולענפים מקבילים (החלטה 261).

def open_requests(db: Session, debts: list[Debt], actor: User) -> list[MakeupRequest]:
    from .makeup_requests import open_requests as _open
    return _open(db, debts, actor)


def decide_eligibility(db: Session, mrs: list[MakeupRequest], actor: User, approve: bool, note: str | None) -> None:
    from .makeup_requests import decide_eligibility as _decide
    _decide(db, mrs, actor, approve, note)


# ---------------- מועדים (026, 027) ----------------

def slot_matches(slot: MakeupSlot, debt: Debt) -> bool:
    return any(e.id == debt.event_id for e in slot.events) or (
        debt.subject_id is not None and any(s.id == debt.subject_id for s in slot.subjects))


def slots_for(db: Session, debt: Debt) -> list[MakeupSlot]:
    slots = db.query(MakeupSlot).filter(MakeupSlot.status.in_([SlotStatus.published, SlotStatus.changed]),
                                        MakeupSlot.date > today()).order_by(MakeupSlot.date).all()
    return [s for s in slots if slot_matches(s, debt)]


def makeups_on_day(db: Session, student_id: int, d: date, exclude_mr: int | None = None) -> list[MakeupRequest]:
    """מבחני ההשלמה של התלמידה ביום: משובצות, וגם בקשות שממתינות לאישור המרכזת עם אותו יום – כדי שלא
    תבקש יותר מ-makeups.max_per_day ביום (הצעה §6.3, החלטה 313)."""
    rows = (db.query(MakeupRequest).join(Debt, Debt.id == MakeupRequest.debt_id)
            .join(MakeupSlot, MakeupSlot.id == MakeupRequest.slot_id)
            .filter(Debt.student_id == student_id, MakeupSlot.date == d,
                    MakeupRequest.status.in_([MRStatus.placed, MRStatus.awaiting_eligibility])).all())
    return [r for r in rows if r.id != exclude_mr]


def day_is_full(db: Session, student_id: int, d: date, exclude_mr: int | None = None) -> bool:
    return len(makeups_on_day(db, student_id, d, exclude_mr)) >= app_settings.get("makeups.max_per_day", db)


def slot_examinees(db: Session, slot: MakeupSlot, statuses=(MRStatus.placed,), *,
                   detailed: bool = False) -> list[MakeupRequest]:
    """detailed – גם החובה, התלמידה, המבחן וכל הבקשות של החובה, למסך המועד, בלי שאילתה לכל נבחנת (FIX77)."""
    q = db.query(MakeupRequest).filter(MakeupRequest.slot_id == slot.id, MakeupRequest.status.in_(list(statuses)))
    if detailed:
        debt = selectinload(MakeupRequest.debt)
        q = q.options(debt.selectinload(Debt.student), debt.selectinload(Debt.event),
                      debt.selectinload(Debt.requests))
    return q.all()


def slot_counts(db: Session, slot_ids: list[int], statuses=(MRStatus.placed,)) -> dict[int, int]:
    """מספר הנבחנות בכל מועד (כמו len(slot_examinees)) בשאילתת GROUP BY אחת, לרשימת מועדים (FIX77)."""
    if not slot_ids:
        return {}
    return dict(db.query(MakeupRequest.slot_id, func.count(MakeupRequest.id))  # type: ignore[arg-type]
                .filter(MakeupRequest.slot_id.in_(slot_ids), MakeupRequest.status.in_(list(statuses)))
                .group_by(MakeupRequest.slot_id).all())


# בחירת יום, אישור המרכזת, שיבוץ אוטומטי והחלפת יום: services/makeup_placement.py (M4, #153).


# ---------------- תוצאות (038–040) ----------------

def set_result(db: Session, mr: MakeupRequest, result: str, actor: User, reason: str | None = None,
               grade: float | None = None, corrected: bool = False) -> None:
    """הפונקציה היחידה לתוצאה (הזנה ידנית, ייבוא ותיקון): passed / failed / no_show. M5, החלטה 712: התלמידה מקבלת
    רק את התוצאה, בלי ציון, ועם הפעולה הבאה: "לא עברה" או "לא הגיעה" – להירשם שוב ליום השלמה."""
    if mr.status != MRStatus.placed:
        bad("אפשר להזין תוצאה רק לנבחנת משובצת")
    debt = mr.debt
    slot = mr.slot
    title = debt.event.title
    prefix = "תיקון: " if corrected else ""
    renew = f"/me/makeups?renew={debt.id}"
    # תיקון הוא הודעה נפרדת (בלי איחוד עם ההודעה הקודמת), כדי שכפתור הפעולה לא ייעלם
    kw = {"group_key": None if corrected else f"makeup-result-{mr.id}", "ref_type": "makeup_request", "ref_id": mr.id}
    # בקשת החלפה או ביטול שממתינה למרכזת מתבטלת: הנבחנת כבר נבחנה (או סומנה שלא הגיעה), ואין מה לאשר (FIX5)
    for sc in db.query(SlotChangeRequest).filter_by(request_id=mr.id, status="pending").all():
        sc.status = "cancelled"
        record(db, "makeup_request", mr.id, "בקשת ה" + ("החלפה" if sc.kind == "change" else "ביטול") +
               " בוטלה: הוזנה תוצאה", actor=actor)
    mr.grade = grade
    if result in (r.value for r in MRResult):
        mr.result = MRResult(result)
    if result == "passed":
        set_mr_status(db, mr, MRStatus.passed, actor)
        set_debt_status(db, debt, DebtStatus.closed_passed, actor)
        notify(db, debt.student, "result", f"{prefix}עברת בהצלחה את ההשלמה ב{title}", link="/me/makeups", **kw)
    elif result == "failed":
        set_mr_status(db, mr, MRStatus.failed, actor)
        set_debt_status(db, debt, DebtStatus.open, actor)
        notify(db, debt.student, "result", f"{prefix}לא עברת את ההשלמה ב{title}",
               body="כדי להשלים את המבחן צריך להגיש בקשה חדשה ליום השלמה", link=renew,
               needs_action=True, action_label="הגישי בקשה חדשה", **kw)
    elif result == "no_show":
        if not (reason or "").strip():
            bad("יש לציין סיבה לאי-הגעה")
        mr.no_show_reason = reason
        set_mr_status(db, mr, MRStatus.no_show, actor, reason)
        # הזכאות בתוקף: אותה בקשה חוזרת לבחירת מועד (§5.6, BR-17). התוצאה והסיבה נשמרות בבקשה ובהיסטוריה
        # session_id נשאר על המועד שהוחמץ עד שתבחר מועד חדש, כדי שיופיע בתוצאות המועד (החלטה 176)
        set_mr_status(db, mr, MRStatus.awaiting_session_choice, actor, "לא הגיעה – הזכאות בתוקף")
        notify(db, debt.student, "result", f"{prefix}לא הגעת להשלמה ב{title}",
               body="הזכאות שלך בתוקף. צריך להירשם שוב ליום השלמה", link=renew,
               needs_action=True, action_label="לבחירת יום השלמה", **kw)
    else:
        bad("תוצאה לא מוכרת")
    cancel_calls_for(db, mr)
    bus.publish(db, bus.MakeupResultEntered(request=mr, result=result, actor=actor))
    if slot and not slot_examinees(db, slot):
        set_session_status(db, slot, SlotStatus.completed, actor)


# ---------------- צינתוק (M6): הלוגיקה ב-services/voice_calls.py ----------------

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
