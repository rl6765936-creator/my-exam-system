"""מועדי השלמה אצל המזכירות: יצירה ופרסום, שינוי, ביטול, הערות וטופסי מבחן (M2, #147).

עסקי §7.1.1, §7.1.5; טכנולוגי §4.6, §6 (makeups.missing_forms), §10.2. החלטות 250–258.
מעבר סטטוס של מועד רק דרך makeup.set_session_status, ושל בקשה רק דרך makeup.set_mr_status.
אף פונקציה כאן לא עושה commit: נקודת הקצה (או תשתית המשימות) עושה commit בסוף.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, time

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from ..clock import now, today
from ..models import (
    EXAM_TYPES, Debt, Event, EventStatus, InvalidMakeupTransition, MakeupForm, MakeupRequest, MakeupSlot, MRStatus, Notification, SlotComment,
    SlotStatus, StoredFile, Subject, User,
)
from ..security import bad
from . import app_settings
from .history import record
from . import bus
from .makeup import (
    cancel_calls_for, makeups_on_day, schedule_call, set_mr_status, set_session_status, slot_examinees,
)
from .notify import coordinators, mark_handled, mark_handled_by_key, notify, notify_many, secretaries
from .school_calendar import SchoolDays
from .util import fmt_date, fmt_time, plural_he

# מי "משובצת" למועד לצורך הודעות, שחרור בביטול וטופס חסר (החלטה 253). מאז M4 רק "שובצה": בקשה שממתינה
# לאישור המרכזת לא מופיעה ברשימת היום (הצעה §4), ומטופלת ב-makeup_placement.release_pending (החלטה 319)
ASSIGNED = (MRStatus.placed,)
# אושרה וממתינה לתשלום: המקום שמור לה, ולכן שינוי או ביטול של המועד חל עליה כמו על משובצת (החלטה 1690)
RESERVED = (MRStatus.placed, MRStatus.approved_unpaid)
PENDING = (MRStatus.awaiting_eligibility,)
# מועד שעוד אפשר לשנות או לבטל (SESSION_TRANSITIONS: רק מ"פורסם" או "שונה")
OPEN_SESSION = (SlotStatus.published, SlotStatus.changed)
# בקשה במצב כזה, עם תוצאה ועם המועד עליה, נבחנה במועד הזה (או לא הגיעה אליו). "שובצה" לא כאן: תוצאת "לא הגיעה"
# ממועד קודם נשארת על הבקשה גם אחרי שהיא שובצה למועד חדש (החלטה 1190)
WITH_RESULT = (MRStatus.passed, MRStatus.failed, MRStatus.no_show, MRStatus.awaiting_session_choice)


def _when(s: MakeupSlot) -> str:
    return f"{fmt_date(s.date)} בשעה {fmt_time(s.time)}"


def _names(s: MakeupSlot) -> str:
    return ", ".join([x.name for x in s.subjects] + [x.title for x in s.events])


def _load_targets(db: Session, subject_ids: list[int], event_ids: list[int]) -> tuple[list[Subject], list[Event]]:
    """מקצועות או מבחנים מקוריים (עסקי §7.1.1). מבחן מקורי = מבחן (פנימי או חיצוני) שלא בוטל."""
    if not subject_ids and not event_ids:
        bad("יש לבחור מקצועות או מבחנים")
    subjects = db.query(Subject).filter(Subject.id.in_(subject_ids)).all() if subject_ids else []
    if len(subjects) != len(set(subject_ids)):
        bad("מקצוע לא נמצא")
    events = db.query(Event).filter(Event.id.in_(event_ids)).all() if event_ids else []
    if len(events) != len(set(event_ids)):
        bad("מבחן לא נמצא")
    for e in events:
        if e.type not in EXAM_TYPES or e.status == EventStatus.cancelled:
            bad(f"\"{e.title}\" אינו מבחן שאפשר להשלים")
    return subjects, events


def _check_date(d: date) -> None:
    if d < today():
        bad("אי אפשר לקבוע מועד השלמה בתאריך שעבר")


def has_results(db: Session, s: MakeupSlot) -> bool:
    return any(mr.result is not None for mr in slot_examinees(db, s, WITH_RESULT))


def sessions_with_results(db: Session, slot_ids: list[int]) -> set[int]:
    """המועדים מתוך slot_ids שכבר הוזנה בהם תוצאה (כמו has_results), בשאילתה אחת לרשימה (FIX77)."""
    if not slot_ids:
        return set()
    return {sid for (sid,) in db.query(MakeupRequest.slot_id).filter(
        MakeupRequest.slot_id.in_(slot_ids), MakeupRequest.status.in_(list(WITH_RESULT)),
        MakeupRequest.result.is_not(None)).distinct() if sid is not None}


def is_editable(db: Session, s: MakeupSlot, with_results: set[int] | None = None) -> bool:
    """אפשר לשנות או לבטל: מועד פתוח שיומו לא עבר, ושעוד לא הוזנה בו תוצאה (החלטה 1190).
    with_results – תוצאת sessions_with_results שכבר חושבה לרשימה."""
    if not (s.status in OPEN_SESSION and s.date >= today()):
        return False
    return s.id not in with_results if with_results is not None else not has_results(db, s)


def ensure_not_started(db: Session, s: MakeupSlot) -> None:
    """409 למועד שעבר או שכבר הוזנו בו תוצאות, גם אם הסטטוס עוד "פורסם" או "שונה": המועד נשאר פתוח עד
    המשימה היומית, או עד שהוזנו התוצאות של כל המשובצות (החלטה 1190)."""
    if has_results(db, s):
        raise HTTPException(409, {"code": "session_has_results", "details": None,
                                  "message_he": "כבר הוזנו תוצאות במועד הזה, ואי אפשר לשנות או לבטל אותו"})
    if s.date < today():
        raise HTTPException(409, {"code": "session_past", "details": None,
                                  "message_he": "המועד כבר עבר, ואי אפשר לשנות או לבטל אותו"})


# ---------------- יצירה ופרסום (026) ----------------

def create_session(db: Session, d: date, t: time, subject_ids: list[int], event_ids: list[int],
                   actor: User) -> MakeupSlot:
    """המזכירות יוצרת ומפרסמת מיד, בלי אישור. אין הגבלת מקומות ואין חדרים. כל המרכזות מקבלות התראה."""
    _check_date(d)
    subjects, events = _load_targets(db, subject_ids, event_ids)
    s = MakeupSlot(date=d, time=t, created_by_id=actor.id)  # נוצר כ"פורסם" (SESSION_TRANSITIONS[None])
    s.subjects, s.events = subjects, events
    db.add(s)
    db.flush()
    record(db, "slot", s.id, "מועד השלמה פורסם", actor=actor,
           new={"date": s.date, "time": fmt_time(s.time), "status": s.status, "subjects": [x.name for x in subjects],
                "exams": [x.title for x in events]})
    notify_many(db, coordinators(db), kind="session_published", title=f"פורסם מועד השלמה: {_when(s)}",
                body=_names(s), link=f"/slots/{s.id}", ref_type="slot", ref_id=s.id)
    bus.publish(db, bus.MakeupSessionPublished(slot=s, actor=actor))  # M4: שיבוץ אוטומטי של מי שלא עברה
    return s


# ---------------- שינוי (027) ----------------

@dataclass
class ChangePlan:
    """מה יקרה אם השינוי יישמר. משמש גם לתצוגת ההשפעה (טכנולוגי §10.1: /preview) וגם לשמירה."""
    keep: list[MakeupRequest] = field(default_factory=list)       # נשארות משובצות ומקבלות הודעה
    release: list[MakeupRequest] = field(default_factory=list)    # המבחן שלהן הוצא מהמועד ← חזרה לבחירת מועד
    over_limit: list[MakeupRequest] = field(default_factory=list)  # בתאריך החדש יהיו לה יותר מ-max_per_day
    # ממתינות לאישור שיאבדו את היום: כולן כשהתאריך זז (החלטה 971), ואחרת רק מי שהמבחן שלהן הוצא (M4)
    pending_release: list[MakeupRequest] = field(default_factory=list)
    date_changed: bool = False
    targets_changed: bool = False


def plan_change(db: Session, s: MakeupSlot, d: date, t: time, subjects: list[Subject], events: list[Event]) -> ChangePlan:
    plan = ChangePlan(date_changed=(d, t) != (s.date, s.time),
                      targets_changed=({x.id for x in subjects}, {x.id for x in events})
                      != ({x.id for x in s.subjects}, {x.id for x in s.events}))
    subject_ids, event_ids = {x.id for x in subjects}, {x.id for x in events}
    limit = app_settings.get("makeups.max_per_day", db)
    for mr in slot_examinees(db, s, RESERVED):
        # אותו כלל כמו makeup.slot_matches, מול המקצועות והמבחנים החדשים
        if mr.debt.event_id not in event_ids and mr.debt.subject_id not in subject_ids:
            plan.release.append(mr)
            continue
        plan.keep.append(mr)
    if d != s.date:
        # כל המבחנים של התלמידה במועד עוברים יחד: סופרים אותם עם מה שכבר יש לה ביום החדש (החלטה 1192)
        moving = Counter(mr.debt.student_id for mr in plan.keep)
        over = {sid for sid, n in moving.items() if n + len(makeups_on_day(db, sid, d)) > limit}
        plan.over_limit = [mr for mr in plan.keep if mr.debt.student_id in over]
    for mr in slot_examinees(db, s, PENDING):
        if d != s.date or mr.debt.event_id not in event_ids and mr.debt.subject_id not in subject_ids:
            plan.pending_release.append(mr)
    return plan


def _release(db: Session, mr: MakeupRequest, actor: User, reason: str, title: str) -> None:
    """שיבוץ שמתבטל בגלל המועד: חזרה ל"אפשר לבחור מועד", הזכאות נשמרת (עסקי §7.1.1 #3, הצעה §6.3).
    בקשת החלפה שממתינה לשיבוץ הזה מתבטלת: אין יותר מה להחליף."""
    from ..models import SlotChangeRequest
    for cr in db.query(SlotChangeRequest).filter_by(request_id=mr.id, status="pending").all():
        cr.status = "cancelled"
    cancel_calls_for(db, mr)
    set_mr_status(db, mr, MRStatus.awaiting_session_choice, actor, reason)
    mr.slot_id = None
    mr.payment_due_at = None
    mr.placement_approved_by_id = None
    mr.placement_approved_at = None
    notify(db, mr.debt.student, "session_cancelled", title, body=f"{reason}. אפשר לבחור מועד אחר",
           link="/me/makeups", action_label="לבחירת מועד")


def change_session(db: Session, s: MakeupSlot, d: date, t: time, subject_ids: list[int], event_ids: list[int],
                   reason: str, actor: User) -> ChangePlan:
    """שינוי תאריך, שעה או מבחנים, עם נימוק חובה (עסקי §7.1.1 #3). הנבחנות והמרכזות מקבלות התראה."""
    reason = (reason or "").strip()
    if not reason:
        bad("נימוק הוא שדה חובה")
    if s.status not in OPEN_SESSION:
        set_session_status(db, s, SlotStatus.changed, actor, reason)  # זורק 409 (מעבר אסור)
    ensure_not_started(db, s)
    _check_date(d)
    subjects, events = _load_targets(db, subject_ids, event_ids)
    plan = plan_change(db, s, d, t, subjects, events)
    if not plan.date_changed and not plan.targets_changed:
        bad("לא שונה דבר במועד")
    day_moved = d != s.date  # רק תאריך שזז מוריד את הבקשות הממתינות מהיום (החלטה 971)
    old = {"date": s.date, "time": fmt_time(s.time), "subjects": [x.name for x in s.subjects],
           "exams": [x.title for x in s.events]}
    s.date, s.time = d, t
    s.subjects, s.events = subjects, events
    set_session_status(db, s, SlotStatus.changed, actor, reason)
    if day_moved:
        # ההתראה "חסר טופס" הייתה לתאריך הקודם. לקראת התאריך החדש נשלחת התראה חדשה אם עדיין חסר (החלטות 256, 1030)
        mark_handled(db, "slot", s.id, actor, kind="missing_form")
    record(db, "slot", s.id, "שינוי מועד השלמה", actor=actor, old=old, reason=reason,
           new={"date": s.date, "time": fmt_time(s.time), "subjects": [x.name for x in subjects],
                "exams": [x.title for x in events]})
    for mr in plan.release:
        _release(db, mr, actor, reason, f"המבחן ב{mr.debt.event.title} הוצא ממועד ההשלמה")
    from .makeup_placement import cancel_changes_to, release_pending
    if day_moved:
        # בקשה שממתינה לאישור עם היום שזז: נשארת ממתינה בלי יום, והתלמידה מתבקשת לבחור יום אחר.
        # כך המרכזת לא תאשר שיבוץ לתאריך שהתלמידה לא בחרה, ובלי בדיקת max_per_day (החלטות 319, 971)
        release_pending(db, s, actor, reason)
    elif plan.pending_release:
        release_pending(db, s, actor, reason, only=plan.pending_release)
    if plan.targets_changed and not day_moved:
        # בקשת החלפה ליום הזה שהמבחן שלה הוצא: אין מה לאשר (החלטה 1191). כשהתאריך זז, release_pending מבטל את כולן
        cancel_changes_to(db, s, actor, reason, unmatched_only=True)
    if plan.date_changed:
        # רק השעה השתנתה: גם מי שממתינה לאישור עם היום הזה מקבלת הודעה על השעה החדשה
        waiting = [] if day_moved else slot_examinees(db, s, PENDING)
        for mr in plan.keep + waiting:
            notify(db, mr.debt.student, "session_changed", f"מועד ההשלמה ב{mr.debt.event.title} שונה",
                   body=f"המועד החדש: {_when(s)}. {reason}", link="/me/makeups", group_key=f"session-change-{s.id}")
            if mr.status == MRStatus.placed:
                cancel_calls_for(db, mr)
                schedule_call(db, mr)
    notify_many(db, coordinators(db), kind="session_changed", title=f"מועד השלמה שונה: {_when(s)}",
                body=f"{_names(s)}. {reason}", link=f"/slots/{s.id}", group_key=f"session-change-{s.id}",
                ref_type="slot", ref_id=s.id)
    return plan


# ---------------- ביטול (027) ----------------

def cancel_session(db: Session, s: MakeupSlot, reason: str, actor: User) -> int:
    """ביטול עם נימוק חובה. כל השיבוצים חוזרים ל"אפשר לבחור מועד" (הזכאות נשמרת). בקשות שממתינות לאישור
    נשארות ממתינות, בלי יום (החלטה 319). מחזיר כמה שוחררו (משובצות וממתינות)."""
    reason = (reason or "").strip()
    if not reason:
        bad("נימוק הוא שדה חובה")
    if s.status == SlotStatus.cancelled:  # "בוטל" שוב אינו מעבר ב-set_session_status, אבל ביטול כפול אסור
        raise InvalidMakeupTransition("makeup_session", s.status, SlotStatus.cancelled)
    if s.status in OPEN_SESSION:  # "התקיים" ו"הושלם": 409 של מכונת המצבים, למטה
        ensure_not_started(db, s)
    released = slot_examinees(db, s, RESERVED)
    set_session_status(db, s, SlotStatus.cancelled, actor, reason)  # 409 אם המועד כבר התקיים או בוטל
    mark_handled(db, "slot", s.id, actor, kind="missing_form")  # אין מועד, אין טופס חסר (החלטה 1030)
    for mr in released:
        _release(db, mr, actor, reason, f"מועד ההשלמה ב{mr.debt.event.title} בוטל")
    from .makeup_placement import release_pending
    pending = release_pending(db, s, actor, reason)
    notify_many(db, coordinators(db), kind="session_cancelled", title=f"מועד השלמה בוטל: {_when(s)}",
                body=f"{_names(s)}. {reason}", link=f"/slots/{s.id}", ref_type="slot", ref_id=s.id)
    return len(released) + pending


# ---------------- הערות (026) ----------------

def add_comment(db: Session, s: MakeupSlot, text: str, actor: User) -> SlotComment:
    """כל מרכזת יכולה להעיר על מועד (כולן קיבלו התראה על הפרסום). הערה של מרכזת מגיעה למזכירות."""
    from ..security import is_secretary
    text = (text or "").strip()
    if not text:
        bad("ההערה ריקה")
    c = SlotComment(slot_id=s.id, user_id=actor.id, text=text)
    db.add(c)
    db.flush()
    if not is_secretary(actor):
        notify_many(db, secretaries(db), kind="session_comment", title=f"הערה של {actor.full_name} על מועד {fmt_date(s.date)}",
                    body=text, link=f"/slots/{s.id}", ref_type="slot", ref_id=s.id)
    return c


# ---------------- טופס מבחן השלמה (036) ----------------

def require_exam(event: Event) -> None:
    """טופס השלמה רק למבחן. נבדק בנקודת הקצה לפני שהקובץ נשמר באחסון (FIX61), ושוב ב-save_form."""
    if event.type not in EXAM_TYPES:
        bad("טופס השלמה אפשר להעלות רק למבחן")


def save_form(db: Session, event: Event, f: StoredFile, actor: User) -> tuple[MakeupForm, bool]:
    """טופס אחד לכל מבחן מקורי (§4.6: PK original_event_id). העלאה חוזרת מחליפה. מחזיר (טופס, האם הוחלף)."""
    require_exam(event)
    form = db.get(MakeupForm, event.id)
    replaced = form is not None
    old = {"file": form.file.name} if form else None
    if form:
        form.file, form.uploaded_by, form.uploaded_at = f, actor, now()  # דרך היחסים, כדי שהתשובה תראה את החדש
    else:
        form = MakeupForm(event_id=event.id, file=f, uploaded_by=actor)
        db.add(form)
    db.flush()
    record(db, "event", event.id, "החלפת טופס השלמה" if replaced else "העלאת טופס השלמה", actor=actor,
           old=old, new={"file": f.name})
    # הטופס הועלה: ההתראות "חסר טופס השלמה" של המבחן, בכל המועדים, טופלו (החלטות 144, 1030)
    mark_handled_by_key(db, "missing_form", f"missing-form-{event.id}-", actor)
    return form, replaced


def session_exam_ids(db: Session, s: MakeupSlot) -> list[int]:
    """המבחנים המקוריים שנבחנים במועד בפועל: של הנבחנות שבחרו בו, ועוד המבחנים שנקבעו בו במפורש."""
    ids = [e.id for e in s.events]
    for mr in slot_examinees(db, s, ASSIGNED):
        if mr.debt.event_id not in ids:
            ids.append(mr.debt.event_id)
    return ids


def missing_forms(db: Session) -> list[tuple[MakeupSlot, Event, int]]:
    """מועד בעוד עד makeups.missing_form_school_days ימי לימודים, ובו מבחן עם נבחנות ובלי טופס.

    שורה לכל זוג של מועד ומבחן. מספר קבוע של שאילתות, בלי קשר למספר המועדים והנבחנות (FIX56, החלטה 1260)."""
    sd = SchoolDays(db)
    window = app_settings.get("makeups.missing_form_school_days", db)
    slots = [s for s in (db.query(MakeupSlot).filter(MakeupSlot.status.in_(list(OPEN_SESSION)), MakeupSlot.date >= today())
                         .order_by(MakeupSlot.date, MakeupSlot.id).all())
             if sd.between(today(), s.date) <= window]
    if not slots:
        return []
    rows = (db.query(MakeupRequest.slot_id, Debt.event_id, func.count(MakeupRequest.id))
            .join(Debt, MakeupRequest.debt_id == Debt.id)
            .filter(MakeupRequest.slot_id.in_([s.id for s in slots]), MakeupRequest.status.in_(list(ASSIGNED)))
            .group_by(MakeupRequest.slot_id, Debt.event_id).all())
    eids = {eid for _, eid, _ in rows}
    if not eids:
        return []
    has_form = {eid for (eid,) in db.query(MakeupForm.event_id).filter(MakeupForm.event_id.in_(eids)).all()}
    missing = eids - has_form
    events = {e.id: e for e in db.query(Event).options(selectinload(Event.subject), selectinload(Event.owner))
              .filter(Event.id.in_(missing)).all()} if missing else {}
    counts: dict[int, dict[int, int]] = {}
    for sid, eid, n in rows:
        if eid in events:
            counts.setdefault(sid, {})[eid] = n
    return [(s, events[eid], n) for s in slots for eid, n in sorted(counts.get(s.id, {}).items())]


def exam_coordinator_id(e: Event) -> int | None:
    """מזהה מרכזת המבחן: מרכזת המקצוע, ואם אין – בעלת המבחן (אותו כלל כמו exam_coordinator, בלי שאילתה)."""
    if e.subject and e.subject.coordinator_id:
        return e.subject.coordinator_id
    return e.owner_id


def missing_forms_by_event(db: Session, ids: set[int],
                           rows: list[tuple[MakeupSlot, Event, int]] | None = None) -> dict[int, list[tuple[MakeupSlot, int]]]:
    """"חסר טופס השלמה" של מרכזת: המבחנים שמרכזת המבחן שלהם ב-ids (היא ומי שהיא מחליפה, החלטה 256), כל מבחן פעם
    אחת, עם המועדים הקרובים שלו (מהקרוב לרחוק) ומספר הנבחנות בכל מועד. הכלל היחיד לאזור 1, למונה ולרשימה
    (FIX56, החלטה 1260)."""
    out: dict[int, list[tuple[MakeupSlot, int]]] = {}
    for s, e, n in (missing_forms(db) if rows is None else rows):
        if exam_coordinator_id(e) in ids:
            out.setdefault(e.id, []).append((s, n))
    return out


def notify_missing_forms(db: Session) -> dict:
    """המשימה makeups.missing_forms (§6). התראה אחת למרכזת המבחן לכל מבחן, מועד ותאריך – גם בהרצה חוזרת.
    אם המועד נדחה לתאריך אחר, ההתראה נשלחת שוב לקראת התאריך החדש (החלטה 256)."""
    sent = 0
    keys: set[str] = set()
    for s, e, n in missing_forms(db):
        key = f"missing-form-{e.id}-{s.id}-{s.date.isoformat()}"
        keys.add(key)
        if db.query(Notification.id).filter(Notification.group_key == key).first():
            continue
        coord = exam_coordinator(db, e)
        if coord is None:
            continue
        notify(db, coord, "missing_form", f"חסר טופס השלמה: {e.title}",
               body=f"מועד ההשלמה {_when(s)}, {plural_he(n, 'נבחנת אחת', 'נבחנות')}", link=f"/slots/{s.id}", group_key=key,
               needs_action=True, action_label="להעלאת טופס", ref_type="slot", ref_id=s.id)
        sent += 1
    # רשת ביטחון: התראה פתוחה שהמצב שלה כבר לא "חסר טופס" (למשל הנבחנות שוחררו מהמועד) – טופלה (החלטה 1030)
    stale = [n for n in db.query(Notification).filter(Notification.kind == "missing_form",
                                                      Notification.needs_action.is_(True),
                                                      Notification.handled_at.is_(None)).all()
             if n.group_key and n.group_key not in keys]
    for n in stale:
        mark_handled_by_key(db, "missing_form", n.group_key or "-", None)
    return {"notified": sent, "closed": len(stale)}


def exam_coordinator(db: Session, e: Event) -> User | None:
    """מרכזת המבחן: מרכזת המקצוע, ואם אין – בעלת המבחן (כמו makeup.subject_coordinator לחובה)."""
    if e.subject and e.subject.coordinator_id:
        return db.get(User, e.subject.coordinator_id)
    return e.owner


def teacher_of(mr: MakeupRequest) -> str | None:
    """המורה של הנבחנת: המורה שנרשמה בחובה, ואם אין – המורה של המבחן (כמו בערכת ה-PDF)."""
    return mr.debt.teacher_name or mr.debt.event.teacher_name


# ---------------- רשימה למזכירה לפני יום ההשלמה (FIX54, #318; החלטה 1240) ----------------

def remind_day_list(db: Session) -> dict:
    """המשימה makeups.day_list: ביום הלימודים שלפני יום ההשלמה, כל מזכירה מקבלת הודעה עם קישור לדף המועד,
    שבו רשימת הנבחנות (אקסל) וערכת ה-PDF, עם המקצוע והמורה של כל נבחנת, כדי להכין לכל אחת את המבחן שלה
    (הערת המרכזות, 20.12). רק מועד פתוח עם נבחנות משובצות. אידמפוטנטית: הודעה אחת למזכירה לכל מועד ותאריך,
    ומועד שהוזז מקבל הודעה שוב לקראת התאריך החדש."""
    sd = SchoolDays(db)
    if not sd.is_school_day(today()):
        return {"notified": 0, "skipped": "not_school_day"}
    until = sd.add(today(), 1)  # יום הלימודים הבא (אחרי שבת או חג – היום שאחריהם)
    sent = 0
    slots = (db.query(MakeupSlot).filter(MakeupSlot.status.in_(list(OPEN_SESSION)), MakeupSlot.date > today(),
                                         MakeupSlot.date <= until).order_by(MakeupSlot.date, MakeupSlot.id).all())
    for s in slots:
        exs = slot_examinees(db, s, ASSIGNED)
        if not exs:
            continue
        key = f"makeup-day-list-{s.id}-{s.date.isoformat()}"
        subjects = sorted({m.debt.subject.name for m in exs if m.debt.subject})
        for sec in secretaries(db):
            if db.query(Notification.id).filter(Notification.group_key == key, Notification.user_id == sec.id).first():
                continue
            notify(db, sec, "makeup_day_list", f"יום השלמה {_when(s)}: רשימת הנבחנות",
                   body=plural_he(len(exs), "נבחנת אחת", "נבחנות") + (f" · {', '.join(subjects)}" if subjects else "") +
                        " · ברשימה המקצוע והמורה של כל נבחנת, להכנת המבחנים",
                   link=f"/slots/{s.id}", channels=("in_app", "email"), group_key=key,
                   action_label="להורדת הרשימה", ref_type="slot", ref_id=s.id)
            sent += 1
    return {"notified": sent}
