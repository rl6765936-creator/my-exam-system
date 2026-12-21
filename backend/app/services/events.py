"""אירועים: יצירה, פרסום, בקשות אישור, שינוי תאריך, ביטול, שינוי רשימה ושרשרת החלפות.

משימות 017, 018, 059, 061, 062, 066, 067, 069–073, 076, 077, 082–087.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session, selectinload

from ..clock import today
from . import app_settings
from ..models import (
    EXAM_TYPES, ApprovalDecision, ApprovalRequest, Event, EventParticipant, EventSource, EventStatus, EventType, ListStatus, ParticipantOrigin, RequestKind, RequestStatus, Student, User,
)
from ..security import bad, is_kodesh, is_kodesh_domain
from . import bus
from . import clash as engine
from .groups import participant_ids
from .history import record
from .notify import notify, users_with
from .event_edit import _EVENT_LINK, check_limits, notify_change, record_change
from .published_changes import drop_student_requests
from .school_calendar import SchoolDays
from .student_updates import NEW_DATE_PREFIX, merge_date_change
from .util import EVENT_TYPE_LABEL, WEEKDAYS, fmt_date, fmt_time, plural_he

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
    # FIX57 (#325): השם נשמר בלי רווחים בקצוות (כמו בתיקון פרטים), ואורך ומספרים נבדקים מול גבולות המסד
    data["title"] = (data.get("title") or "").strip()
    if isinstance(data.get("teacher_name"), str):
        data["teacher_name"] = data["teacher_name"].strip() or None
    if not data["title"]:
        bad("שם או מקצוע הוא שדה חובה")
    check_limits(data)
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


def check_not_past(event_type: EventType, d: date) -> None:
    """QA399 (#399, החלטה 1541): לא קובעים ולא מפרסמים אירוע בתאריך שעבר (היום עצמו מותר), כמו מועד השלמה
    (`makeup_sessions._check_date`). אחרת מסך הבית של המזכירה מציג משימת נוכחות למבחן שלא התקיים."""
    if d < today():
        what = "מבחן" if EventType(event_type) in EXAM_TYPES else "אירוע"
        raise HTTPException(400, {"code": "past_date", "message_he": f"אי אפשר לקבוע {what} בתאריך שעבר",
                                  "details": {"date": d.isoformat()}})


def check_school_day(db: Session, event_type: EventType, d: date) -> None:
    err = school_day_error(db, event_type, d)
    if err:
        raise HTTPException(400, {"code": "not_school_day", "message_he": err, "details": {"date": d.isoformat()}})



def exceptional_day(db: Session, event_type: EventType, d: date) -> dict | None:
    """FIX36 (#289, החלטה 1060): מבחן ביום שבהגדרה `events.exam_exceptional_weekdays` (ברירת מחדל: שישי) נקבע רק
    במקרה חריג. לא נחסם, אבל צריך אישור מפורש (`confirm_friday`). שאר סוגי האירועים לא משתנים. מחזיר את פרטי
    האזהרה ללקוח, או None."""
    if EventType(event_type) not in EXAM_TYPES:
        return None
    if app_settings.PY_WEEKDAY.get(d.weekday()) not in app_settings.get(app_settings.EXAM_EXCEPTIONAL_WEEKDAYS_KEY, db):
        return None
    return {"code": "exceptional_day", "date": d.isoformat(), "weekday": WEEKDAYS[d.weekday()],
            "message_he": f"{fmt_date(d)}: מבחן ביום {WEEKDAYS[d.weekday()]} נקבע רק במקרה חריג"}


def record_exceptional_day(db: Session, e: Event, d: date, actor: User, typed_by: User | None) -> None:
    """האישור המפורש של "מקרה חריג" נרשם בהיסטוריה של האירוע (החלטה 1060)."""
    record(db, "event", e.id, f"אישור מקרה חריג: מבחן ביום {WEEKDAYS[d.weekday()]}", actor=actor, typed_by=typed_by,
           new={"date": d})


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


def notify_kodesh_partner(db: Session, event: Event, actor: User, what: str, body: str | None = None,
                          group_key: str | None = None, link=_EVENT_LINK) -> None:
    """ברכה ופסי: כשאחת משנה אירוע שהשנייה יצרה, השנייה מקבלת הודעה. link=None – בלי קישור (האירוע נמחק)."""
    if is_kodesh_domain(event) and event.owner_id != actor.id and event.owner and event.owner.has_perm("kodesh"):
        notify(db, event.owner, "kodesh_partner", f"{actor.full_name} {what}: {event.title}",
               body=body or fmt_date(event.date), link=event_link(event) if link is _EVENT_LINK else link,
               channels=("in_app",), group_key=group_key)


def notify_owner_of_change(db: Session, event: Event, actor: User, typed_by: User | None, what: str,
                           body: str | None, link=_EVENT_LINK) -> None:
    """FIX57 (#325, החלטה 1270), FIX70 (#358, החלטה 1426): הודעה לבעלת האירוע כשמישהי אחרת פעלה באירוע שלה.
    מאז #260 (החלטה 1581) – דרך `event_edit.notify_change`, עם השם של מי שפעלה ולא "מזכירה". actor – בשם מי,
    typed_by – מי שהקלידה. שותפה לקודש שהועברה כ-typed_by פועלת בזכות עצמה (החלטה 535).
    link=None – בלי קישור (האירוע נמחק)."""
    if typed_by is not None and is_kodesh(typed_by) and is_kodesh_domain(event):
        actor, typed_by = typed_by, None
    notify_change(db, event, actor, typed_by, what, body or "", link=link)


def check_event(db: Session, event: Event, *, on_date: date | None = None, student_ids=None,
                extra_exclude: set[int] | None = None, overrides=None) -> list[engine.Finding]:
    """בדיקת התנגשויות של אירוע לפני שכותבים על סמך התוצאה. נועלת עד סוף הטרנזקציה (FIX68, החלטה 1380)."""
    from . import approvals  # ייבוא מאוחר: approvals משתמש במודול הזה
    approvals.lock_schedule(db)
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
               ref_type="event", ref_id=event.id, group_key=f"event-change-{event.id}")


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
    """מאשרת "לא זמינה עד" – הבקשה מנותבת למחליפה. המימוש: services/approvals (E4)."""
    from . import approvals
    return user_id, approvals.acting_for(db, user_id)


# שאר הפונקציות של בקשות אישור עברו למודול services/approvals (E4, #154). השמות כאן נשארו כדי שקוראות
# קיימות (הטופס, שינוי תאריך, שרשרת, ייבוא) לא ישתנו; קוד חדש קורא ישירות ל-approvals.

def request_due(db: Session, event_date: date, urgent_flag: bool) -> tuple[bool, datetime]:
    from . import approvals
    return approvals.response_due(db, event_date, urgent_flag)


def approvers_needed(findings: list[engine.Finding], requester: User) -> set[int]:
    from . import approvals
    return approvals.approvers_needed(findings, requester)


def create_request(db: Session, *, event: Event, kind: RequestKind, findings: list[engine.Finding],
                   requester: User, reason: str | None, urgent_flag: bool, old=None, new=None,
                   approver_ids: set[int] | None = None, target_date: date | None = None,
                   typed_by: User | None = None, urgent_dates: Iterable[date] = (),
                   sent_actor: User | None = None) -> ApprovalRequest:
    from . import approvals
    return approvals.create_approval_request(db, event=event, kind=kind, findings=findings, requester=requester,
                                             reason=reason, urgent=urgent_flag, old=old, new=new,
                                             approver_ids=approver_ids, target_date=target_date, typed_by=typed_by,
                                             urgent_dates=urgent_dates, sent_actor=sent_actor)


def can_decide(db: Session, user: User, d: ApprovalDecision) -> bool:
    from . import approvals
    return approvals.can_vote(db, user, d)


def decide(db: Session, req: ApprovalRequest, user: User, decision: str, note: str | None) -> ApprovalRequest:
    from . import approvals
    return approvals.vote(db, req, user, decision, note)


def apply_request(db: Session, req: ApprovalRequest, approver: User | None) -> None:
    from . import approvals
    req.status = RequestStatus.approved
    approvals.EXECUTORS[req.kind].apply(db, req, approver)


def cancel_request(db: Session, req: ApprovalRequest, user: User) -> None:
    from . import approvals
    approvals.cancel_by_requester(db, req, user)


def expire_and_remind(db: Session) -> dict:
    from . import approvals
    return approvals.tick(db)


# ---------------- שינוי תאריך (082, 083) ----------------

def date_rules_error(db: Session, event: Event, new_date: date) -> str | None:
    if new_date == event.date:  # FIX23 (#264): אחרת האירוע מסומן "הוזז" והתלמידות מקבלות "הוקדם" (עסקי §5.2.5)
        return "התאריך החדש זהה לתאריך הנוכחי"
    # FIX11 (#228): לא מזיזים אירוע שכבר התקיים, ולא מזיזים אל היום או אל העבר (תלמידות היו מקבלות "הוקדם")
    if event.date < today():
        return "האירוע כבר התקיים ואי אפשר להזיז אותו"
    # FIX64 (#347): מבחן של היום שכבר הוזנה לו נוכחות – הנוכחות והחובות היו נשארים על מבחן עתידי בלי אפשרות לתקן
    if event.list_status != ListStatus.none:
        return "כבר הוזנה נוכחות למבחן, ואי אפשר להזיז אותו"
    if new_date <= today():
        return "התאריך החדש חייב להיות אחרי היום"
    day_err = school_day_error(db, event.type, new_date)
    if day_err:
        return day_err
    if event.type not in POSTPONE_TYPES or event.type == EventType.external_exam:
        # מבחן חיצוני: הגוף החיצוני מזיז אותו, והמוסד רק מתעד. "קבוע" ו"לא ניתן לדחייה" לא חוסמים (הצעת 18.12 §6.1)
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
                      typed_by: User | None = None, approver: User | None = None, by_chain: bool = False,
                      tell_owner: bool = True) -> None:
    """tell_owner=False: בעלת האירוע מקבלת על השינוי הודעה אחרת (תשובה לבקשה, הזזה אוטומטית), החלטה 1581."""
    old = event.date
    adj = adjacent_coordinators(db, event, [old, new_date])
    event.date = new_date
    event.moved = True
    record_change(db, event, "date", "שינוי תאריך" + (" (שרשרת)" if by_chain else ""), actor=actor,
                            typed_by=typed_by, old={"date": old}, new={"date": new_date}, reason=reason,
                            approver=approver)
    # הודעה לתלמידות: רק התאריך החדש, כמה שינויים מאוחדים להודעה אחת. הקדמה: גם צינתוק (הצעת 18.12 §6)
    channels = ("in_app", "call") if new_date < old and app_settings.get("changes.call_on_advance", db) else ("in_app",)
    for s in students_of(db, participant_ids(event)):
        notify(db, s, "event_moved", f"{event.title} הוזז" if new_date > old else f"{event.title} הוקדם",
               body=f"{NEW_DATE_PREFIX} {fmt_date(new_date)} בשעה {fmt_time(event.time)}",
               link=student_event_link(event), channels=channels, group_key=f"event-change-{event.id}",
               ref_type="event", ref_id=event.id, merge=merge_date_change, any_day=True)
    for u, e, c in adj:
        notify(db, u, "adjacent_change", f"מבחן לתלמידות שלך זז: {event.title}",
               body=f"מ-{fmt_date(old)} ל-{fmt_date(new_date)}. {plural_he(c, 'תלמידה אחת משותפת', 'תלמידות משותפות')} עם \"{e.title}\"",
               link=f"/board?date={new_date.isoformat()}", channels=("digest",), ref_type="event", ref_id=event.id)
    if tell_owner:
        notify_change(db, event, actor, typed_by, "שינתה תאריך", f"{fmt_date(old)} ← {fmt_date(new_date)}")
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
    record_change(db, event, "cancel", "ביטול", actor=actor, typed_by=typed_by, old={"status": old},
                            new={"status": event.status}, reason=reason)
    for s in students_of(db, participant_ids(event)):
        notify(db, s, "event_cancelled", f"{event.title} בוטל", body=f"היה אמור להתקיים ב-{fmt_date(event.date)}",
               link="/me", group_key=f"event-change-{event.id}", ref_type="event", ref_id=event.id, any_day=True)
    for u, e, c in adj:
        notify(db, u, "adjacent_change", f"מבחן לתלמידות שלך בוטל: {event.title}", body=fmt_date(event.date),
               channels=("digest",), ref_type="event", ref_id=event.id)
    for r in db.query(ApprovalRequest).filter_by(event_id=event.id, status=RequestStatus.pending).all():
        r.status = RequestStatus.cancelled
    # תזכורות שתלויות במבחן (רשימה שממתינה לאישור המרכזת) יורדות; הימים החסומים מחושבים מהסטטוס, ולכן משתחררים
    event.list_status = ListStatus.none
    event.list_pending_since = None
    event.needs_attention = None
    notify_change(db, event, actor, typed_by, "ביטלה", reason)
    bus.publish(db, bus.EventCancelled(event=event, reason=reason, actor=actor))


# ---------------- שינוי רשימה (085) ----------------

def change_list(db: Session, event: Event, add_ids: set[int], remove_ids: set[int], reason: str, actor: User,
                typed_by: User | None = None, urgent: bool = False, requester: User | None = None) -> dict:
    """actor – מי שינתה (להיסטוריה ולהודעות); requester – מי שקובעת אילו התנגשויות צריכות אישור (בעלת האירוע)."""
    requester = requester or actor
    if not (reason or "").strip():
        bad("סיבה היא שדה חובה")
    existing = {p.student_id: p for p in event.participants}
    removed = []
    for sid in remove_ids:
        p = existing.get(sid)
        if p and not p.manually_excluded:
            p.manually_excluded = True
            removed.append(sid)
    if removed:
        # גם דחייה מאושרת מתבטלת יחד עם החובה שלה, ו"נדחה באישור" מתאפס: אחרת תלמידה שמוחזרת לרשימה נשארת
        # "נדחה באישור" בלי חובה (החלטה 1500)
        drop_student_requests(db, event, actor, "הוצאת מרשימת הנבחנות", set(removed), reset_approved=True)
    for s in students_of(db, removed):
        notify(db, s, "list_removed", f"הוסרת מהרשימה של {event.title}", body=fmt_date(event.date),
               group_key=f"event-change-{event.id}", ref_type="event", ref_id=event.id)
    added, pending = [], []
    to_add = [sid for sid in add_ids if sid not in existing or existing[sid].manually_excluded]
    findings = []
    if to_add and event.type in EXAM_TYPES:
        findings = check_event(db, event, student_ids=set(to_add))
    clash_students = {sid for f in findings if f.kind == "clash" and f.approver_id != requester.id for sid in f.student_ids}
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
               group_key=f"event-change-{event.id}", ref_type="event", ref_id=event.id)
    record_change(db, event, "participants", "שינוי רשימת נבחנות", actor=actor, typed_by=typed_by,
                            new={"added": added, "removed": removed, "pending": pending}, reason=reason)
    if added or removed or pending:
        # FIX70 (#358): בעלת האירוע יודעת כשמישהי אחרת שינתה את הרשימה. #260: עם השם של מי שפעלה, ולפי
        # ההגדרה האישית שלה (events.notify_list_and_files, החלטה 1581)
        notify_change(db, event, actor, typed_by, "שינתה את רשימת הנבחנות",
                      f"נוספו {len(added)}, הוצאו {len(removed)}, ממתינות לאישור {len(pending)}. סיבה: {reason}",
                      optional=True)
    req = None
    if pending:
        rel = [f for f in findings if set(f.student_ids) & set(pending)]
        req = create_request(db, event=event, kind=RequestKind.list, findings=rel, requester=requester, reason=reason,
                             urgent_flag=urgent, new={"add": pending}, sent_actor=actor, typed_by=typed_by)
    return {"added": added, "removed": removed, "pending": pending, "request_id": req.id if req else None}


# ---------------- שרשרת החלפות (086, 087) ----------------
# הלוגיקה ב-`services/chain.py` (C2, #166). כאן נשארו נקודות הכניסה שמהן הנתיבים והבדיקות קוראים.

def chain_search(db: Session, event: Event, target: date, max_swaps: int | None = None,
                 limit: int | None = None) -> list[dict]:
    """שרשראות אפשריות להזזת המבחן ליום תפוס (לא משנה נתונים). עד chain.max_swaps מבחנים, כולל הראשון."""
    from . import chain
    return chain.search(db, event, target, max_exams=max_swaps, limit=limit)


def chain_request(db: Session, event: Event, steps: list[dict], reason: str, actor: User, urgent: bool,
                  typed_by: User | None = None, sent_actor: User | None = None) -> ApprovalRequest:
    from . import chain
    return chain.request(db, event, steps, reason, actor, urgent, typed_by=typed_by, sent_actor=sent_actor)
