"""שינויים באירוע שפורסם: תיקון פרטים (077) ורישום שינוי אחד ל-event_changes ול-audit_log (E6, #155).

עסקי §5.1.5, §5.2.3 סעיף 6, §12 #4 ו-#8 · טכנולוגי §4.3, §4.4 · החלטות 525–534.

- record_change – נקודת רישום אחת לכל שינוי באירוע שפורסם (פרטים, תאריך, ביטול, רשימה): שורה ב-event_changes
  ורשומה ב-audit_log (services/history.record), באותה טרנזקציה ובלי commit.
- fix_details – תיקון פרטים: רק השדות ב-EDITABLE, ושעה באותו יום. התלמידות מקבלות עדכון רק אם התיבה
  "לעדכן את התלמידות" נשארה מסומנת, ורק על שדות שהן רואות.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import ChangeType, Event, EventChange, EventStatus, User
from ..security import acting_for, bad, is_kodesh, is_kodesh_domain
from . import coordinator_prefs
from .groups import participant_ids
from .history import _jsonable, record
from .notify import notify
from .util import fmt_date, fmt_time

# מה מותר לשנות אחרי הפרסום (עסקי §5.1.5). קבצים – בנקודות הקצה של הקבצים. תאריך, ביטול ורשימה – במסלולי "שינוי"
EDITABLE: dict[str, str] = {
    "title": "שם",
    "description": "תיאור",
    "duration_minutes": "משך",
    "teacher_name": "מורה",
    "internal_notes": "הערות פנימיות",
    "time": "שעה",
}
REQUIRED = {"title", "time"}
_EVENT_LINK = object()  # ברירת מחדל בהודעות למרכזות: קישור לדף האירוע
STAFF_ONLY = {"internal_notes"}  # התלמידות לא רואות הערות פנימיות (עסקי §5.2.2), ולכן לא מקבלות עליהן עדכון

# FIX57 (#325, החלטה 1270): גבולות טכניים של עמודות המסד. ערך מעבר להם נכשל במסד ומחזיר 500, ולכן נבדק כאן
# ומחזיר 400 בעברית. זה לא גבול עסקי (אם צריך גבול עסקי – שאלה ט113)
INT_MAX = 2_147_483_647  # INTEGER ב-PostgreSQL
TEXT_LABELS: dict[str, str] = {"title": "שם או מקצוע", "teacher_name": "שם המורה"}
NUMBER_LABELS: dict[str, str] = {
    "duration_minutes": "משך האירוע",
    "blocked_before": "ימים חסומים לפני",
    "blocked_after": "ימים חסומים אחרי",
    "max_postpone_days": "מקסימום ימי דחייה",
    "max_advance_days": "מקסימום ימי הקדמה",
}


def check_limits(data: dict) -> None:
    """שם ארוך מהעמודה או מספר גדול מ-INTEGER: 400 עם הודעה בעברית, במקום כישלון במסד."""
    for f, label in TEXT_LABELS.items():
        v = data.get(f)
        limit = Event.__table__.c[f].type.length
        if isinstance(v, str) and len(v) > limit:
            bad(f"{label} יכול להכיל עד {limit} תווים")
    for f, label in NUMBER_LABELS.items():
        v = data.get(f)
        if isinstance(v, int) and abs(v) > INT_MAX:
            bad(f"המספר בשדה \"{label}\" גדול מדי")


def record_change(db: Session, event: Event, change_type: ChangeType | str, action: str, *, actor: User | None,
                  typed_by: User | None = None, old=None, new=None, reason: str | None = None,
                  approver: User | None = None, approval_request_id: int | None = None,
                  notify_students: bool | None = None) -> EventChange:
    """רושמת שינוי באירוע: event_changes (טכנולוגי §4.4) ו-audit_log (מסך ההיסטוריה). בלי commit."""
    record(db, "event", event.id, action, actor=actor, typed_by=typed_by, old=old, new=new, reason=reason,
           approver=approver)
    typed = typed_by or actor
    ch = EventChange(event_id=event.id, change_type=ChangeType(change_type), old_value=_jsonable(old),
                     new_value=_jsonable(new), reason=reason, approval_request_id=approval_request_id,
                     notify_students=notify_students, actor_id=actor.id if actor else None,
                     typed_by_id=typed.id if typed else None)
    db.add(ch)
    return ch


def not_editable_error(fields) -> None:
    from fastapi import HTTPException
    names = sorted(fields)
    raise HTTPException(400, {
        "code": "field_not_editable",
        "message_he": ("אחרי הפרסום אפשר לתקן רק שם, תיאור, משך, מורה, קבצים, הערות ושעה באותו יום. "
                       "תאריך, ביטול ורשימת נבחנות משנים במסלול \"שינוי\""),
        "details": {"fields": names},
    })


def _clean(field: str, v):
    if isinstance(v, str):
        v = v.strip() or None
    if field in REQUIRED and v is None:
        bad(f"{EDITABLE[field]} הוא שדה חובה")
    if field == "duration_minutes" and v is not None and v < 1:
        bad("משך האירוע הוא מספר דקות חיובי")
    check_limits({field: v})
    return v


def fix_details(db: Session, event: Event, sent: dict, *, actor: User, typed_by: User | None,
                notify_students: bool) -> dict:
    """מחילה תיקון פרטים על אירוע שפורסם. sent – רק השדות שנשלחו (מתוך EDITABLE); None או "" מנקה שדה רשות.

    מחזירה {"old": ..., "new": ...} של מה שהשתנה בפועל (ריק – לא נרשם ולא נשלח כלום).
    """
    if event.status in (EventStatus.draft, EventStatus.pending_approval, EventStatus.rejected, EventStatus.expired):
        bad("לפני הפרסום עורכים את האירוע כולו (כפתור \"עריכה\")")
    if event.status != EventStatus.published:
        bad("אפשר לתקן פרטים רק באירוע שפורסם")
    extra = set(sent) - set(EDITABLE)
    if extra:
        not_editable_error(extra)
    old, new = {}, {}
    for f, raw in sent.items():
        v = _clean(f, raw)
        if v != getattr(event, f):
            old[f], new[f] = getattr(event, f), v
    if not new:
        return {"old": old, "new": new}
    # U3 (החלטה 614): שני מבחנים באותו יום מותרים רק כשהשעות לא חופפות. שינוי שעה או משך שיוצר חפיפה
    # חדשה עם אירוע של אותן תלמידות – לא נשמר. מה שכבר חפף לפני התיקון לא חוסם.
    hours_change = bool({"time", "duration_minutes"} & set(new))
    if hours_change:
        from . import clash as engine
        from .events import check_event
        clashes_before = {c.event_id for c in check_event(db, event) if c.kind == engine.CLASH}
    for f, v in new.items():
        setattr(event, f, v)
    if hours_change:
        new_clash = [c for c in check_event(db, event) if c.kind == engine.CLASH and c.event_id not in clashes_before]
        if new_clash:
            db.rollback()
            bad(f"בשעות האלה המבחן חופף ל{new_clash[0].title} של אותן תלמידות באותו יום. "
                "אפשר לבחור שעה אחרת או לשנות את התאריך")
    event.notify_students_on_edit = notify_students
    record_change(db, event, ChangeType.details, "תיקון פרטים", actor=actor, typed_by=typed_by, old=old, new=new,
                  notify_students=notify_students)
    visible = [f for f in new if f not in STAFF_ONLY]
    if notify_students and visible:
        from .events import student_event_link, students_of
        from .student_updates import merge_details
        what = ", ".join(EDITABLE[f] for f in visible)
        for s in students_of(db, participant_ids(event)):
            notify(db, s, "event_details", f"עודכנו פרטים ב{event.title}",
                   body=f"מה עודכן: {what}. {fmt_date(event.date)} בשעה {fmt_time(event.time)}",
                   link=student_event_link(event), group_key=f"event-change-{event.id}",
                   ref_type="event", ref_id=event.id, merge=merge_details)
    notify_change(db, event, actor, typed_by, "תיקנה פרטים", ", ".join(EDITABLE[f] for f in new))
    return {"old": old, "new": new}


def notify_change(db: Session, event: Event, actor: User, typed_by: User | None, did: str, body: str, *,
                  optional: bool = False, group_key: str | None = None, link=_EVENT_LINK) -> None:
    """למרכזות על שינוי באירוע שפורסם (פרטים, תאריך, ביטול, רשימה, קבצים). did – הפעולה: "ביטלה", "שינתה תאריך".
    הודעה אחת לכל מרכזת שלא תיקנה בעצמה (החלטות 528, 536, 1581): מי שפעלו בשמה – "בשמך"; בעלת האירוע, כשתיקנה
    מרכזת אחרת בזכות עצמה – הודעת השותפה לקודש, ואם הבעלים או המתקנת אינן אחראיות קודש – הודעה רגילה.
    optional – שינוי רשימה או קבצים: רק למי שלא כיבתה את ההודעה ב"ההגדרות שלי". link=None – בלי קישור (האירוע נמחק)."""
    from .events import event_link, notify_kodesh_partner
    href = event_link(event) if link is _EVENT_LINK else link

    def wants(u: User) -> bool:
        return not optional or coordinator_prefs.notify_list_and_files(db, u)

    if typed_by is not None and typed_by.id != actor.id and wants(actor):
        notify(db, actor, "on_behalf", f"{typed_by.full_name} {did} בשמך: {event.title}",
               body=body, link=href, channels=("digest",), group_key=group_key)
    if actor.id == event.owner_id or not wants(event.owner):
        return
    if is_kodesh_domain(event) and is_kodesh(actor) and event.owner.has_perm("kodesh"):
        notify_kodesh_partner(db, event, actor, did, body, group_key=group_key, link=link)
    else:
        notify(db, event.owner, "event_fixed", f"{(typed_by or actor).full_name} {did}: {event.title}",
               body=body, link=href, channels=("digest",), group_key=group_key)


def require_files_editable(event: Event) -> None:
    """קבצים הם חלק מתיקון הפרטים (החלטה 529), ואירוע שבוטל סגור לתיקון (fix_details). לכן אי אפשר לצרף אליו
    קובץ או להסיר ממנו קובץ (FIX61, החלטה 1312). לפני הפרסום ובאירוע שפורסם – מותר כמו קודם."""
    if event.status == EventStatus.cancelled:
        bad("האירוע בוטל, ואי אפשר לצרף אליו קבצים או להסיר אותם")


def record_file(db: Session, event: Event, user: User, *, old=None, new=None) -> None:
    """צירוף או הסרה של קובץ (קבצים הם חלק מתיקון הפרטים, עסקי §5.1.5). התלמידות לא רואות קבצים, ולכן אין להן
    עדכון. באירוע שפורסם – גם שורה ב-event_changes והודעה לבעלת האירוע; לפני הפרסום – רק היסטוריה."""
    action = "צירוף קובץ" if new else "הסרת קובץ"
    actor = acting_for(db, user, event)  # כמו בתיקון פרטים (החלטות 535, 1580)
    typed_by = user if user.id != actor.id else None
    if event.status == EventStatus.published:
        record_change(db, event, ChangeType.details, action, actor=actor, typed_by=typed_by, old=old, new=new,
                      notify_students=False)
        did = "צירפה קובץ" if new else "הסירה קובץ"
        # כמה קבצים באותו יום – הודעה אחת, עם כל השמות
        notify_change(db, event, actor, typed_by, did, (new or old)["file"], optional=True,
                      group_key=f"event-file-{'add' if new else 'remove'}-{event.id}-{user.id}")
    else:
        record(db, "event", event.id, action, actor=actor, typed_by=typed_by, old=old, new=new)
