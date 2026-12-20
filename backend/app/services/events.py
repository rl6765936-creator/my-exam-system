"""אירועים: יצירה, פרסום, בקשות אישור, שינוי תאריך, ביטול, שינוי רשימה ושרשרת החלפות.

משימות 017, 018, 059, 061, 062, 066, 067, 069–073, 076, 077, 082–087.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session, selectinload

from ..clock import now, today
from . import app_settings
from ..models import (
    EXAM_TYPES, ApprovalDecision, ApprovalRequest, Chain, Event, EventParticipant, EventSource, EventStatus, EventType, ParticipantOrigin, PostponeRequest, PostponeStatus, RequestKind, RequestStatus, Student, User,
)
from ..security import active_substitute, bad, is_kodesh_domain
from . import bus
from . import clash as engine
from .groups import participant_ids
from .history import record
from .notify import notify, users_with
from .school_calendar import SchoolDays
from .util import EVENT_TYPE_LABEL, fmt_date, fmt_time

NOTIFY_ON_PUBLISH = {EventType.internal_exam, EventType.external_exam, EventType.submission, EventType.project}
POSTPONE_TYPES = {EventType.internal_exam, EventType.external_exam, EventType.submission, EventType.project}


# ---------------- אימות הטופס (059) ----------------
# אילו שדות שייכים לכל סוג (עסקי §9.1, החלטה 181). הלקוח מחזיק עותק של אותה טבלה ב-frontend/src/eventForm.ts.
PREP_START_TYPES = {EventType.project, EventType.submission}  # "תחילת תקופת הכנה: פרויקט ועבודה"
BLOCKED_DAYS_TYPES = set(EXAM_TYPES)  # מנוע ההתנגשויות משתמש בימים החסומים רק בין מבחנים (טכנולוגי §5.2)
POSTPONE_FIELD_TYPES = {EventType.internal_exam, EventType.submission, EventType.project}  # חיצוני: נעול
NON_SCHOOL_DAY_TYPES_KEY = "events.non_school_day_types"  # ⏳ החלטה 182


def normalize_fields(data: dict) -> dict:
    """אוכף את כללי הטופס לפי סוג, גם בשרת: שדות חובה, טווחים, ושדות שלא שייכים לסוג מתאפסים."""
    t = EventType(data["type"])
    if not (data.get("title") or "").strip():
        bad("שם או מקצוע הוא שדה חובה")
    if data.get("date") is None or data.get("time") is None:
        bad("תאריך ושעה הם שדות חובה")
    if data.get("group_type") is None:
        bad("קבוצה היא שדה חובה")
    if t not in PREP_START_TYPES:
        data["prep_start"] = None
    elif data.get("prep_start") and data["prep_start"] > data["date"]:
        bad("תחילת תקופת ההכנה צריכה להיות לפני מועד האירוע")
    if t == EventType.external_exam:
        data["fixed"] = True  # חיצוני = קבוע אוטומטית, ושדות הדחייה נעולים
    if t not in POSTPONE_FIELD_TYPES:
        data["postponable"] = False
        data["allow_advance"] = False
    if not data.get("postponable"):
        data["max_postpone_days"] = None
    elif data.get("max_postpone_days") is not None and data["max_postpone_days"] < 1:
        bad("מקסימום ימי דחייה הוא לפחות יום לימודים אחד")
    # U3 (#186): כמה ימים לכל היותר אפשר להקדים. ריק = בלי הגבלה; בלי "מותר להקדים" אין משמעות לשדה
    if not data.get("allow_advance"):
        data["max_advance_days"] = None
    elif data.get("max_advance_days") is not None and data["max_advance_days"] < 1:
        bad("מקסימום ימי הקדמה הוא לפחות יום לימודים אחד")
    # U3: מבחן לחלק מהכיתה (קבוצה א' / ב') – רק במבחן
    if t not in BLOCKED_DAYS_TYPES:
        data["partial_class"] = False
    if data.get("duration_minutes") is not None and data["duration_minutes"] < 1:
        bad("משך האירוע הוא מספר דקות חיובי")
    if t in BLOCKED_DAYS_TYPES:
        if data.get("blocked_before") is None:
            bad("ימים חסומים לפני הוא שדה חובה במבחן")
        if data.get("blocked_after") is None:
            data["blocked_after"] = 0  # "אחרי" ברירת מחדל 0
        if data["blocked_before"] < 0 or data["blocked_after"] < 0:
            bad("מספר הימים החסומים לא יכול להיות שלילי")
    else:
        data["blocked_before"] = data["blocked_after"] = 0
    if data.get("fixed") is None:
        bad("קבוע או גמיש הוא שדה חובה")
    return data


def school_day_error(db: Session, event_type: EventType, d: date) -> str | None:
    """אירוע לא חל ביום שאינו יום לימודים, חוץ מהסוגים שבהגדרה (טכנולוגי §5.1, החלטה 182)."""
    if SchoolDays(db).is_school_day(d):
        return None
    if EventType(event_type).value in app_settings.get(NON_SCHOOL_DAY_TYPES_KEY, db):
        return None
    return f"{fmt_date(d)} אינו יום לימודים (שבת, חג או חופשה). אפשר לבחור יום לימודים אחר"


def check_school_day(db: Session, event_type: EventType, d: date) -> None:
    err = school_day_error(db, event_type, d)
    if err:
        raise HTTPException(400, {"code": "not_school_day", "message_he": err, "details": {"date": d.isoformat()}})


# ---------------- עזרים ----------------

def creation_snapshot(e: Event) -> dict:
    """מה נרשם בהיסטוריה ביצירת אירוע (עסקי §5.1.1 סעיף 9, §9.2): השדות הבסיסיים, הבעלות והמקור."""
    return {"type": e.type, "title": e.title, "subject_id": e.subject_id, "group_type": e.group_type,
            "group_id": e.group_id, "date": e.date, "time": e.time, "owner_id": e.owner_id,
            "typed_by_id": e.typed_by_id, "source": e.source}


def event_link(e: Event) -> str:
    return f"/events/{e.id}"


def student_event_link(e: Event) -> str:
    return f"/me?event={e.id}"


def students_of(db: Session, ids) -> list[Student]:
    ids = list(ids)
    return db.query(Student).filter(Student.id.in_(ids)).all() if ids else []


def kodesh_partners(db: Session, user: User) -> list[User]:
    return [u for u in users_with(db, "coordinator") if u.has_perm("kodesh") and u.id != user.id]


def notify_kodesh_partner(db: Session, event: Event, actor: User, what: str) -> None:
    """ברכה ופסי: כשאחת משנה אירוע שהשנייה יצרה, השנייה מקבלת הודעה."""
    if is_kodesh_domain(event) and event.owner_id != actor.id and event.owner and event.owner.has_perm("kodesh"):
        notify(db, event.owner, "kodesh_partner", f"{actor.full_name} {what}: {event.title}",
               body=fmt_date(event.date), link=event_link(event), channels=("in_app",))


def check_event(db: Session, event: Event, *, on_date: date | None = None, student_ids=None,
                extra_exclude: set[int] | None = None, overrides=None) -> list[engine.Finding]:
    proposed = engine.ProposedEvent.from_event(event, on_date=on_date, student_ids=student_ids)
    return engine.check(db, proposed, exclude_event_ids=extra_exclude, overrides=overrides)


def findings_view(db: Session, viewer: User, findings: list[engine.Finding], my_student_ids: set[int]) -> list[dict]:
    """פרטי התנגשות: שמות רק של התלמידות של המרכזת עצמה."""
    out = []
    for f in findings:
        d = f.as_dict()
        d["count"] = len(f.student_ids)
        d["subkind_label"] = engine.SUBKIND_LABEL.get(f.subkind, f.subkind)
        mine = [s for s in students_of(db, set(f.student_ids) & my_student_ids)]
        d["my_student_names"] = sorted(s.full_name for s in mine)
        d["approver_name"] = f.owner_name
        d["needs_approval_from_me"] = f.approver_id == viewer.id
        d.pop("student_ids", None)
        out.append(d)
    return out


def alternatives_for(db: Session, event: Event, target: date | None = None, allowed=None,
                     student_ids=None) -> list[dict]:
    return engine.alternatives(
        db, target=target or event.date,
        student_ids=set(student_ids) if student_ids is not None else participant_ids(event),
        event_type=event.type, blocked_before=event.blocked_before, blocked_after=event.blocked_after,
        exclude_event_ids={event.id}, allowed=allowed, time=event.time, duration_minutes=event.duration_minutes,
    )


# ---------------- פרסום ----------------

def publish(db: Session, event: Event, actor: User | None, *, notify_students: bool = True,
            approver: User | None = None) -> None:
    old = event.status
    event.status = EventStatus.published
    record(db, "event", event.id, "פרסום", actor=actor, old={"status": old}, new={"status": event.status},
           approver=approver)
    notify_draft_owners(db, event)
    bus.publish(db, bus.EventPublished(event=event, actor=actor, notify_students=notify_students))


@bus.subscribe(bus.EventPublished)
def _notify_participants_on_publish(db: Session, ev: bus.EventPublished) -> None:
    """notifications מאזין ל-EventPublished (טכנולוגי §2.3): התראה למשתתפות על מבחן, הגשה ופרויקט, חוץ מייבוא."""
    event = ev.event
    if not ev.notify_students or event.source == EventSource.import_ or event.type not in NOTIFY_ON_PUBLISH:
        return
    for s in students_of(db, participant_ids(event)):
        notify(db, s, "event_new", f"{EVENT_TYPE_LABEL[event.type.value]} חדש: {event.title}",
               body=f"{fmt_date(event.date)} בשעה {fmt_time(event.time)}", link=student_event_link(event),
               ref_type="event", ref_id=event.id)


def notify_draft_owners(db: Session, event: Event) -> None:
    """מועד לא סופי (עסקי §5.1.2 סעיף 3): מרכזת אחרת "תפסה את היום" – האירוע שלה (שפורסם, ממתין לאישור או
    זז) היה מתנגש עם הטיוטה לו הטיוטה הייתה מתפרסמת (אותו יום או ימים חסומים, לאותן תלמידות). בעלת הטיוטה
    מקבלת הודעה אחת לכל זוג (טיוטה, אירוע) – group_key. עומס בלבד לא "תופס את היום" (החלטה 404)."""
    ids = participant_ids(event)
    if not ids or event.type not in EXAM_TYPES:
        return
    sd = SchoolDays(db)
    taker = engine.Existing.of(event)
    drafts = db.query(Event).options(selectinload(Event.participants)).filter(
        Event.status == EventStatus.draft, Event.owner_id != event.owner_id, Event.date >= today(),
        Event.date.between(event.date - timedelta(days=engine.WINDOW), event.date + timedelta(days=engine.WINDOW)),
        Event.type.in_(list(EXAM_TYPES))).all()
    for d in drafts:
        if not participant_ids(d) & ids:
            continue
        sub = engine.classify(engine.ProposedEvent.from_event(d), taker, sd)
        if sub is None or sub.startswith("load"):
            continue
        notify(db, d.owner, "draft_taken", f"היום של המועד הלא סופי \"{d.title}\" נתפס",
               body=f"{event.owner.full_name} קבעה ב-{fmt_date(event.date)} את \"{event.title}\" לאותן תלמידות",
               link=event_link(d), ref_type="event", ref_id=d.id, group_key=f"draft-taken-{d.id}-{event.id}")


# ---------------- בקשות אישור (069–072) ----------------

def route_approver(db: Session, user_id: int) -> tuple[int, int | None]:
    """מאשרת "לא זמינה עד" – הבקשה מנותבת למחליפה."""
    sub = active_substitute(db, user_id)
    return user_id, (sub.id if sub else None)


def request_due(event_date: date, urgent_flag: bool) -> tuple[bool, datetime]:
    urgent = urgent_flag or (event_date - today()).days < app_settings.get("approval.urgent_if_days_before")
    hours = app_settings.get("approval.response_hours.urgent" if urgent else "approval.response_hours.normal")
    return urgent, now() + timedelta(hours=hours)


def approvers_needed(findings: list[engine.Finding], requester: User) -> set[int]:
    """התנגשות עם אירוע של המרכזת עצמה – היא מאשרת במקום (070)."""
    return {f.approver_id for f in findings if f.kind == "clash" and f.approver_id and f.approver_id != requester.id}


def create_request(db: Session, *, event: Event, kind: RequestKind, findings: list[engine.Finding],
                   requester: User, reason: str | None, urgent_flag: bool, old=None, new=None,
                   approver_ids: set[int] | None = None, target_date: date | None = None) -> ApprovalRequest:
    approvers = approver_ids if approver_ids is not None else approvers_needed(findings, requester)
    urgent, due = request_due(target_date or event.date, urgent_flag)
    req = ApprovalRequest(event_id=event.id, kind=kind, old_value=old, new_value=new, reason=reason, urgent=urgent,
                          requester_id=requester.id, due_at=due, clashes=[f.as_dict() for f in findings])
    db.add(req)
    db.flush()
    for uid in sorted(approvers):
        orig, acting = route_approver(db, uid)
        db.add(ApprovalDecision(request_id=req.id, approver_id=orig, acting_id=acting))
    db.flush()
    for d in req.decisions:
        target = db.get(User, d.acting_id or d.approver_id)
        channels = ["in_app"]
        if urgent or (target.settings or {}).get("approval_email", "now") == "now":
            channels.append("email")
        kind_label = {"create": "יצירה", "date": "שינוי תאריך", "list": "שינוי רשימה", "chain": "שרשרת"}.get(kind.value, "")
        notify(db, target, "approval_request", f"בקשת אישור על התנגשות: {event.title}" + (" (דחוף)" if urgent else ""),
               body=f"{requester.full_name} מבקשת {kind_label} ל-{fmt_date(target_date or event.date)}",
               link="/", channels=tuple(channels), urgent=urgent, ref_type="approval", ref_id=req.id)
    record(db, "event", event.id, f"נשלחה בקשת אישור ({kind.value})", actor=requester, old=old, new=new,
           reason=reason)
    return req


def can_decide(db: Session, user: User, d: ApprovalDecision) -> bool:
    if user.id in (d.approver_id, d.acting_id):
        return True
    # ברכה ופסי: כל אחת רשאית לאשר התנגשות עם אירוע בתחום כיתות האם וכל המוסד
    if user.has_perm("kodesh"):
        approver = db.get(User, d.approver_id)
        if approver and approver.has_perm("kodesh"):
            return True
    return False


def decide(db: Session, req: ApprovalRequest, user: User, decision: str, note: str | None) -> ApprovalRequest:
    if req.status != RequestStatus.pending:
        who = None
        for d in req.decisions:
            if d.decided_at and d.acting_id:
                who = db.get(User, d.acting_id).full_name
        bad("כבר טופל" + (f" על ידי {who}" if who else ""))
    mine = [d for d in req.decisions if d.decision is None and can_decide(db, user, d)]
    if not mine:
        bad("הבקשה לא ממתינה לאישור שלך")
    if decision == "rejected" and not (note or "").strip():
        bad("דחייה מחייבת נימוק")
    for d in mine:
        d.decision = decision
        d.note = note
        d.decided_at = now()
        d.recorded_by_id = user.id
        d.acting_id = user.id if user.id != d.approver_id else d.acting_id
    approver = user
    record(db, "approval", req.id, "אישור" if decision == "approved" else "דחייה", actor=user, reason=note,
           approver=approver)
    event = req.event
    if decision == "rejected":
        req.status = RequestStatus.rejected
        _on_rejected(db, req, user, note)
    elif all(d.decision == "approved" for d in req.decisions):
        req.status = RequestStatus.approved
        apply_request(db, req, approver)
        notify(db, req.requester, "approval_result", f"הבקשה אושרה: {event.title}",
               body=f"{fmt_date(event.date)}", link=event_link(event), ref_type="event", ref_id=event.id)
    db.flush()
    return req


def _on_rejected(db: Session, req: ApprovalRequest, user: User, note: str | None) -> None:
    event = req.event
    alts = []
    if req.kind == RequestKind.create:
        event.status = EventStatus.rejected
        record(db, "event", event.id, "נדחה", actor=user, reason=note, approver=user)
        alts = alternatives_for(db, event)
    elif req.kind == RequestKind.list:
        for p in event.participants:
            if p.pending_add and p.student_id in (req.new_value or {}).get("add", []):
                p.pending_add = False
                p.manually_excluded = True
    elif req.kind in (RequestKind.date, RequestKind.chain):
        target = date.fromisoformat(req.new_value["date"]) if req.new_value and req.new_value.get("date") else event.date
        alts = alternatives_for(db, event, target, allowed=date_rules_checker(db, event))
        for c in db.query(Chain).filter_by(request_id=req.id).all():
            c.fail_reason = f"{user.full_name} דחתה: {note}"
    body = f"{user.full_name}: {note}"
    if alts:
        body += "\nמועדים חלופיים: " + ", ".join(fmt_date(date.fromisoformat(a["date"])) for a in alts)
    notify(db, req.requester, "approval_result", f"הבקשה נדחתה: {event.title}", body=body,
           link=event_link(event), ref_type="event", ref_id=event.id)


def apply_request(db: Session, req: ApprovalRequest, approver: User | None) -> None:
    event = req.event
    if req.kind == RequestKind.create:
        publish(db, event, req.requester, approver=approver)
    elif req.kind == RequestKind.date:
        apply_date_change(db, event, date.fromisoformat(req.new_value["date"]), req.reason, req.requester,
                          approver=approver)
    elif req.kind == RequestKind.list:
        add = set((req.new_value or {}).get("add", []))
        for p in event.participants:
            if p.student_id in add:
                p.pending_add = False
                p.manually_excluded = False
        for s in students_of(db, add):
            notify(db, s, "list_added", f"נוספת למבחן: {event.title}",
                   body=f"{fmt_date(event.date)} בשעה {fmt_time(event.time)}", link=student_event_link(event))
        record(db, "event", event.id, "שינוי רשימה אושר", actor=req.requester, new=req.new_value,
               reason=req.reason, approver=approver)
    elif req.kind == RequestKind.chain:
        chain = db.query(Chain).filter_by(request_id=req.id).first()
        # הכול או כלום: כל ההזזות בטרנזקציה אחת (ה-commit של הבקשה)
        for step in chain.steps:
            ev = db.get(Event, step["event_id"])
            apply_date_change(db, ev, date.fromisoformat(step["to"]), req.reason or "שרשרת החלפות", req.requester,
                              approver=approver, by_chain=True)


def cancel_request(db: Session, req: ApprovalRequest, user: User) -> None:
    if req.requester_id != user.id:
        bad("רק המבקשת יכולה לבטל את הבקשה")
    if req.status != RequestStatus.pending:
        bad("הבקשה כבר לא ממתינה")
    req.status = RequestStatus.cancelled
    if req.kind == RequestKind.create:
        req.event.status = EventStatus.draft  # חוזר לטיוטה כדי שאפשר יהיה לבחור מועד אחר
    if req.kind == RequestKind.list:
        for p in req.event.participants:
            if p.pending_add:
                p.pending_add = False
                p.manually_excluded = True
    record(db, "approval", req.id, "בוטלה על ידי המבקשת", actor=user)


def expire_and_remind(db: Session) -> dict:
    """תזכורת באמצע הזמן, ופקיעה בסוף. אין אישור אוטומטי בשום מקרה (071)."""
    reminded = expired = 0
    for req in db.query(ApprovalRequest).filter(ApprovalRequest.status == RequestStatus.pending).all():
        total = req.due_at - req.created_at
        if now() >= req.due_at:
            req.status = RequestStatus.expired
            event = req.event
            if req.kind == RequestKind.create:
                event.status = EventStatus.expired
            if req.kind == RequestKind.list:
                for p in event.participants:
                    if p.pending_add:
                        p.pending_add = False
                        p.manually_excluded = True
            target = date.fromisoformat(req.new_value["date"]) if req.new_value and req.new_value.get("date") else event.date
            alts = alternatives_for(db, event, target)
            names = ", ".join(db.get(User, d.approver_id).full_name for d in req.decisions if d.decision is None)
            notify(db, req.requester, "approval_expired", f"הבקשה בוטלה כי לא נענתה: {event.title}",
                   body=f"לא ענו: {names}. מועדים חלופיים: " + (", ".join(fmt_date(date.fromisoformat(a['date'])) for a in alts) or "אין תאריך פנוי בטווח"),
                   link=event_link(event), ref_type="event", ref_id=event.id)
            record(db, "approval", req.id, "בוטלה – עבר הזמן")
            expired += 1
        elif not req.reminded and now() >= req.created_at + total / 2:
            req.reminded = True
            for d in req.decisions:
                if d.decision is None:
                    target = db.get(User, d.acting_id or d.approver_id)
                    notify(db, target, "approval_reminder", f"תזכורת: בקשת אישור ממתינה – {req.event.title}",
                           body=f"נותרו עד {req.due_at.strftime('%d.%m %H:%M')}", link="/",
                           channels=("in_app", "email"), urgent=req.urgent)
            reminded += 1
    db.commit()
    return {"reminded": reminded, "expired": expired}


# ---------------- שינוי תאריך (082, 083) ----------------

def date_rules_error(db: Session, event: Event, new_date: date) -> str | None:
    day_err = school_day_error(db, event.type, new_date)
    if day_err:
        return day_err
    if event.type not in POSTPONE_TYPES:
        return None
    if new_date > event.date:
        if not event.postponable:
            return "המבחן מוגדר \"לא ניתן לדחייה\""
        if event.max_postpone_days is not None:
            sd = SchoolDays(db)
            if sd.between(event.date + timedelta(days=1), new_date + timedelta(days=1)) > event.max_postpone_days:
                return f"מעבר למקסימום ימי הדחייה ({event.max_postpone_days} ימי לימודים)"
    if new_date < event.date:
        if not event.allow_advance:
            return "לא מותר להקדים את המבחן"
        if event.max_advance_days is not None:
            # ימי הלימודים בטווח [התאריך החדש, התאריך המקורי) – כמו בדחייה, בימי לימודים (U3 #186)
            if SchoolDays(db).between(new_date, event.date) > event.max_advance_days:
                return f"מעבר למקסימום ימי ההקדמה ({event.max_advance_days} ימי לימודים)"
    return None


def date_rules_checker(db: Session, event: Event):
    return lambda d: date_rules_error(db, event, d) is None


def adjacent_coordinators(db: Session, event: Event, dates: list[date]) -> list[tuple[User, Event, int]]:
    """מרכזות עם מבחן לאותן תלמידות בימים הסמוכים (יום לימודים לפני ואחרי)."""
    sd = SchoolDays(db)
    ids = participant_ids(event)
    out = {}
    for d in dates:
        lo, hi = sd.add(d, -1), sd.add(d, 1)
        evs = db.query(Event).options(selectinload(Event.participants)).filter(
            Event.status == EventStatus.published, Event.date.between(lo, hi), Event.id != event.id,
            Event.type.in_(list(EXAM_TYPES))).all()
        for e in evs:
            common = len(participant_ids(e) & ids)
            if common and e.owner_id != event.owner_id:
                out[(e.owner_id, e.id)] = (e.owner, e, common)
    return list(out.values())


def change_date_impact(db: Session, event: Event, new_date: date) -> dict:
    findings = check_event(db, event, on_date=new_date)
    adj = adjacent_coordinators(db, event, [event.date, new_date])
    return {
        "students": len(participant_ids(event)),
        "adjacent": [{"coordinator": u.full_name, "event": e.title, "date": e.date.isoformat(), "common": c}
                     for u, e, c in adj],
        "findings": findings,
        "rule_error": date_rules_error(db, event, new_date),
    }


def apply_date_change(db: Session, event: Event, new_date: date, reason: str | None, actor: User, *,
                      typed_by: User | None = None, approver: User | None = None, by_chain: bool = False) -> None:
    old = event.date
    adj = adjacent_coordinators(db, event, [old, new_date])
    event.date = new_date
    event.moved = True
    record(db, "event", event.id, "שינוי תאריך" + (" (שרשרת)" if by_chain else ""), actor=actor,
           typed_by=typed_by, old={"date": old}, new={"date": new_date}, reason=reason, approver=approver)
    # הודעה לתלמידות: רק התאריך החדש, כמה שינויים מאוחדים להודעה אחת
    for s in students_of(db, participant_ids(event)):
        notify(db, s, "event_moved", f"{event.title} הוזז", body=f"המועד החדש: {fmt_date(new_date)} בשעה {fmt_time(event.time)}",
               link=student_event_link(event), group_key=f"event-change-{event.id}", ref_type="event", ref_id=event.id)
    for u, e, c in adj:
        notify(db, u, "adjacent_change", f"מבחן לתלמידות שלך זז: {event.title}",
               body=f"מ-{fmt_date(old)} ל-{fmt_date(new_date)}. {c} תלמידות משותפות עם \"{e.title}\"",
               link=f"/board?date={new_date.isoformat()}", channels=("digest",), ref_type="event", ref_id=event.id)
    notify_kodesh_partner(db, event, actor, "שינתה תאריך")
    if typed_by and typed_by.id != event.owner_id:
        notify(db, event.owner, "on_behalf", f"מזכירה שינתה תאריך בשמך: {event.title}",
               body=f"{typed_by.full_name}: {fmt_date(old)} ← {fmt_date(new_date)}", link=event_link(event),
               channels=("digest",))
    # הימים החסומים זזים עם המבחן (מחושבים מהתאריך). בדיקה חוזרת לטיוטות:
    notify_draft_owners(db, event)
    # התאמת תוצאות/בקשות דחייה ממתינות – נשארות על המבחן
    bus.publish(db, bus.EventDateChanged(event=event, old_date=old, new_date=new_date, reason=reason, actor=actor))


# ---------------- ביטול (084) ----------------

def cancel_event(db: Session, event: Event, reason: str, actor: User, typed_by: User | None = None) -> None:
    if not (reason or "").strip():
        bad("סיבה היא שדה חובה")
    adj = adjacent_coordinators(db, event, [event.date])
    old = event.status
    event.status = EventStatus.cancelled
    record(db, "event", event.id, "ביטול", actor=actor, typed_by=typed_by, old={"status": old},
           new={"status": event.status}, reason=reason)
    for s in students_of(db, participant_ids(event)):
        notify(db, s, "event_cancelled", f"{event.title} בוטל", body=f"היה אמור להתקיים ב-{fmt_date(event.date)}",
               group_key=f"event-change-{event.id}", ref_type="event", ref_id=event.id)
    for u, e, c in adj:
        notify(db, u, "adjacent_change", f"מבחן לתלמידות שלך בוטל: {event.title}", body=fmt_date(event.date),
               channels=("digest",), ref_type="event", ref_id=event.id)
    for r in db.query(ApprovalRequest).filter_by(event_id=event.id, status=RequestStatus.pending).all():
        r.status = RequestStatus.cancelled
    for p in db.query(PostponeRequest).filter_by(event_id=event.id, status=PostponeStatus.pending).all():
        p.status = PostponeStatus.cancelled  # המבחן בוטל: הבקשה מתבטלת (P1; מכונת המצבים במודל)
        record(db, "postpone", p.id, "הבקשה בוטלה: המבחן בוטל", actor=actor, new={"status": p.status})
        notify(db, p.student, "postpone_decision", f"בקשת הדחייה ב{event.title} בוטלה", body="המבחן בוטל",
               ref_type="postpone", ref_id=p.id)
    notify_kodesh_partner(db, event, actor, "ביטלה")
    if typed_by and typed_by.id != event.owner_id:
        notify(db, event.owner, "on_behalf", f"מזכירה ביטלה בשמך: {event.title}", body=reason,
               link=event_link(event), channels=("digest",))
    bus.publish(db, bus.EventCancelled(event=event, reason=reason, actor=actor))


# ---------------- שינוי רשימה (085) ----------------

def change_list(db: Session, event: Event, add_ids: set[int], remove_ids: set[int], reason: str, actor: User,
                typed_by: User | None = None, urgent: bool = False) -> dict:
    if not (reason or "").strip():
        bad("סיבה היא שדה חובה")
    existing = {p.student_id: p for p in event.participants}
    removed = []
    for sid in remove_ids:
        p = existing.get(sid)
        if p and not p.manually_excluded:
            p.manually_excluded = True
            removed.append(sid)
    for s in students_of(db, removed):
        notify(db, s, "list_removed", f"הוסרת מהרשימה של {event.title}", body=fmt_date(event.date),
               group_key=f"event-change-{event.id}")
    added, pending = [], []
    to_add = [sid for sid in add_ids if sid not in existing or existing[sid].manually_excluded]
    findings = []
    if to_add and event.type in EXAM_TYPES:
        findings = check_event(db, event, student_ids=set(to_add))
    clash_students = {sid for f in findings if f.kind == "clash" and f.approver_id != actor.id for sid in f.student_ids}
    for sid in to_add:
        p = existing.get(sid)
        if p is None:
            p = EventParticipant(student_id=sid, origin=ParticipantOrigin.manual)
            event.participants.append(p)
        if sid in clash_students:
            p.pending_add = True
            p.manually_excluded = False
            pending.append(sid)
        else:
            p.manually_excluded = False
            p.pending_add = False
            added.append(sid)
    db.flush()
    for s in students_of(db, added):
        notify(db, s, "list_added", f"נוספת ל{EVENT_TYPE_LABEL[event.type.value]}: {event.title}",
               body=f"{fmt_date(event.date)} בשעה {fmt_time(event.time)}", link=student_event_link(event),
               group_key=f"event-change-{event.id}")
    record(db, "event", event.id, "שינוי רשימת נבחנות", actor=actor, typed_by=typed_by,
           new={"added": added, "removed": removed, "pending": pending}, reason=reason)
    req = None
    if pending:
        rel = [f for f in findings if set(f.student_ids) & set(pending)]
        req = create_request(db, event=event, kind=RequestKind.list, findings=rel, requester=actor, reason=reason,
                             urgent_flag=urgent, new={"add": pending})
    return {"added": added, "removed": removed, "pending": pending, "request_id": req.id if req else None}


# ---------------- שרשרת החלפות (086, 087) ----------------

def _movable(e: Event) -> bool:
    return e.type in EXAM_TYPES and e.postponable and not e.fixed and e.status == EventStatus.published


def chain_search(db: Session, event: Event, target: date, max_swaps: int | None = None, limit: int = 3) -> list[dict]:
    """מבחן 1 עובר למקום של מבחן 2, ומבחן 2 למקום של מבחן 3 (או לתאריך פנוי). לא משנה נתונים."""
    max_swaps = max_swaps or app_settings.get("chain.max_swaps", db)
    sd = SchoolDays(db)
    results: list[dict] = []

    def blockers(ev: Event, d: date, overrides: dict[int, date], moving: set[int]) -> list[engine.Finding] | None:
        f = engine.check(db, engine.ProposedEvent.from_event(ev, on_date=d), overrides=overrides, sd=sd)
        return [x for x in f if x.kind == "clash"]

    def candidate_dates(ev: Event) -> list[date]:
        out = []
        for delta in range(1, 30):
            for d in (ev.date + timedelta(days=delta), ev.date - timedelta(days=delta)):
                if d <= today() or not sd.is_school_day(d):
                    continue
                if date_rules_error(db, ev, d) is None:
                    out.append(d)
        return out

    def search(steps: list[tuple[Event, date]], overrides: dict[int, date], swaps: int):
        if len(results) >= limit:
            return
        ev, d = steps[-1]
        cl = blockers(ev, d, overrides, {e.id for e, _ in steps})
        # אחרי ההזזות, המבחן האחרון לא מתנגש וגם המבחנים הקודמים לא מתנגשים
        if not cl:
            ok = True
            for e2, d2 in steps[:-1]:
                if blockers(e2, d2, overrides, set()):
                    ok = False
                    break
            if ok and len(steps) > 1:
                results.append(_chain_view(db, steps))
            return
        if swaps >= max_swaps:
            return
        others = {f.event_id for f in cl}
        if len(others) != 1:
            return
        blocker = db.get(Event, others.pop())
        if blocker is None or not _movable(blocker) or blocker.id in {e.id for e, _ in steps}:
            return
        for d2 in candidate_dates(blocker):
            new_over = dict(overrides)
            new_over[blocker.id] = d2
            search(steps + [(blocker, d2)], new_over, swaps + 1)
            if len(results) >= limit:
                return

    search([(event, target)], {event.id: target}, 0)
    return results


def _chain_view(db: Session, steps: list[tuple[Event, date]]) -> dict:
    return {
        "steps": [{"event_id": e.id, "title": e.title, "from": e.date.isoformat(), "to": d.isoformat(),
                   "coordinator": e.owner.full_name, "students": len(participant_ids(e))} for e, d in steps],
        "coordinators": sorted({e.owner.full_name for e, _ in steps}),
        "students": len(set().union(*[participant_ids(e) for e, _ in steps])),
    }


def chain_request(db: Session, event: Event, steps: list[dict], reason: str, actor: User, urgent: bool) -> ApprovalRequest:
    # אימות מחדש: השרשרת עדיין תקפה
    target = date.fromisoformat(steps[0]["to"])
    options = chain_search(db, event, target, limit=10)
    if not any([s["event_id"] for s in o["steps"]] == [s["event_id"] for s in steps]
               and [s["to"] for s in o["steps"]] == [s["to"] for s in steps] for o in options):
        bad("השרשרת כבר לא אפשרית. נסי שוב")
    approvers = {db.get(Event, s["event_id"]).owner_id for s in steps} - {actor.id}
    req = create_request(db, event=event, kind=RequestKind.chain, findings=[], requester=actor, reason=reason,
                         urgent_flag=urgent, old={"date": event.date.isoformat()}, new={"date": target.isoformat()},
                         approver_ids=approvers, target_date=target)
    db.add(Chain(request_id=req.id, steps=[{"event_id": s["event_id"], "from": s["from"], "to": s["to"]} for s in steps]))
    if not approvers:
        req.status = RequestStatus.approved
        apply_request(db, req, actor)
    return req
