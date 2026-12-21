"""הלוח של התלמידה (S1, משימות 089–093; עסקי §5.2.1–§5.2.2, טכנולוגי §3.2).

שאילתה אחת שמחזירה את כל מה שמופיע בלוח של תלמידה בטווח תאריכים, בתוך שנת הלימודים הנוכחית:
- אירועים מפורסמים שהיא משתתפת בהם (בלי הוצאה ידנית ובלי הוספה שממתינה לאישור).
- חגים וחופשות מלוח המוסד.
- כל מועדי ההשלמה, כפריט כללי שבולט פחות (החלטה 242).
- מבחני השלמה שהיא שובצה אליהם (בקשה בסטטוס placed), כמבחן שלה עם "- השלמה".

כל פריט מקבל `tab`: הלשונית שאליה הוא שייך (כיתת אם או התמחות), או None כשהוא שייך לכל הלשוניות (החלטה 241).
רק שדות להצגה: בלי הערות פנימיות, קבצים ורשימת משתתפות.
"""
from datetime import date

from sqlalchemy.orm import Session, selectinload

from ..clock import today
from ..models import (
    Debt, DayType, Event, EventParticipant, EventSource, EventStatus, EventType, GroupType, InstitutionDay,
    MakeupRequest, MakeupSlot, MRStatus, Notification, SlotStatus, Student,
)
from .groups import GroupNames, group_name
from .school_calendar import school_year_bounds
from .util import EVENT_TYPE_LABEL, fmt_time

# מועד השלמה שבוטל לא מופיע בלוח; מועד שהתקיים או הושלם נשאר בתאריך שלו (החלטה 242)
VISIBLE_SESSION = (SlotStatus.published, SlotStatus.changed, SlotStatus.held, SlotStatus.completed)
MAKEUP_SUFFIX = " - השלמה"
# התראות שנקראות כשהתלמידה פותחת את האירוע (S2)
EVENT_UPDATE_KINDS = ("event_new", "event_moved", "event_details", "list_added", "postpone_cancelled")


def tab_key(group_type: GroupType | str, group_id: int | None) -> str | None:
    """מפתח הלשונית של קבוצה. אירוע של כל המוסד שייך לכל הלשוניות (None)."""
    gt = GroupType(group_type)
    if gt == GroupType.institution or group_id is None:
        return None
    return f"{gt.value}-{group_id}"


def _group_fields(db: Session, e: Event, names: GroupNames | None = None) -> dict:
    gt = e.group_type
    name = names(gt, e.group_id) if names else group_name(db, gt, e.group_id)
    return {"group": name, "group_type": gt.value, "group_id": e.group_id, "tab": tab_key(gt, e.group_id),
            "specialization": name if gt == GroupType.specialization else None}


def event_view(db: Session, e: Event, p: EventParticipant | None, names: GroupNames | None = None) -> dict:
    """פריט אירוע ללוח ולחלונית הפרטים. משך, מורה ותיאור רק אם מולאו; בפרויקט – תקופת עבודה."""
    d: dict = {"id": e.id, "kind": "event", "type": e.type.value, "type_label": EVENT_TYPE_LABEL[e.type.value],
               "title": e.title, "date": e.date.isoformat(), "time": fmt_time(e.time), **_group_fields(db, e, names),
               "is_new": p is not None and p.seen_at is None and e.source != EventSource.import_, "moved": e.moved}
    if e.duration_minutes:
        d["duration_minutes"] = e.duration_minutes
    if e.teacher_name:
        d["teacher_name"] = e.teacher_name
    if e.description:
        d["description"] = e.description
    if e.type == EventType.project and e.prep_start:
        d["work_period"] = {"from": e.prep_start.isoformat(), "to": e.date.isoformat()}
    return d


def visible_participation(db: Session, student_id: int, event_id: int) -> EventParticipant | None:
    """השתתפות שמראה את האירוע לתלמידה: לא הוצאה ידנית ולא ממתינה לאישור הוספה."""
    return (db.query(EventParticipant)
            .filter_by(event_id=event_id, student_id=student_id, manually_excluded=False, pending_add=False).first())


def mark_event_updates_read(db: Session, st: Student, e: Event) -> int:
    """פתיחת האירוע קוראת את ההתראות שלה עליו (חדש, הוזז, פרטים עודכנו, נוספה לרשימה). לא כותבת commit."""
    return (db.query(Notification)
            .filter(Notification.student_id == st.id, Notification.read.is_(False),
                    Notification.ref_type == "event", Notification.ref_id == e.id,
                    Notification.kind.in_(EVENT_UPDATE_KINDS))
            .update({"read": True}, synchronize_session=False))


def year_range(start: date | None, end: date | None) -> tuple[date, date, date, date]:
    """הטווח המבוקש, חתוך לשנת הלימודים הנוכחית. מחזיר (start, end, year_start, year_end)."""
    ys, ye = school_year_bounds(today())
    return max(start or ys, ys), min(end or ye, ye), ys, ye


def board_items(db: Session, st: Student, start: date, end: date) -> list[dict]:
    items: list[dict] = []
    names = GroupNames(db)  # שמות הקבוצות פעם אחת לכל הלוח, לא שאילתה לכל אירוע (FIX77)
    rows = (db.query(Event, EventParticipant).join(EventParticipant, EventParticipant.event_id == Event.id)
            .filter(EventParticipant.student_id == st.id, EventParticipant.manually_excluded.is_(False),
                    EventParticipant.pending_add.is_(False), Event.status == EventStatus.published,
                    Event.date.between(start, end)).all())
    for e, p in rows:
        items.append(event_view(db, e, p, names))

    for day in db.query(InstitutionDay).filter(InstitutionDay.date.between(start, end)).all():
        items.append({"id": f"day-{day.id}", "kind": "holiday", "type": day.type.value,
                      "type_label": "חג" if day.type == DayType.holiday else "חופשה", "title": day.name,
                      "date": day.date.isoformat(), "tab": None})

    mine: set[int] = set()
    placed = (db.query(MakeupRequest).join(Debt, Debt.id == MakeupRequest.debt_id)
              .join(MakeupSlot, MakeupSlot.id == MakeupRequest.slot_id)
              .options(selectinload(MakeupRequest.slot), selectinload(MakeupRequest.debt).selectinload(Debt.event))
              .filter(Debt.student_id == st.id,
                      MakeupRequest.status.in_([MRStatus.placed, MRStatus.awaiting_eligibility]),
                      MakeupSlot.status != SlotStatus.cancelled, MakeupSlot.date.between(start, end)).all())
    for mr in placed:
        slot, orig = mr.slot, mr.debt.event
        assert slot is not None
        mine.add(slot.id)
        # כמבחן שלה: שם המבחן המקורי עם "- השלמה", ובלשונית של הקבוצה של המבחן המקורי (החלטה 241)
        items.append({"id": f"mk-{mr.id}", "kind": "makeup_mine", "type": "makeup", "type_label": "מבחן השלמה",
                      "title": orig.title + MAKEUP_SUFFIX, "date": slot.date.isoformat(), "time": fmt_time(slot.time),
                      # M4: עד שהמרכזת מאשרת, היום מוצג באפור (הצעה §4)
                      "pending": mr.status == MRStatus.awaiting_eligibility, **_group_fields(db, orig, names)})

    for s in (db.query(MakeupSlot).filter(MakeupSlot.date.between(start, end), MakeupSlot.status.in_(VISIBLE_SESSION))
              .options(selectinload(MakeupSlot.subjects), selectinload(MakeupSlot.events))
              .order_by(MakeupSlot.date, MakeupSlot.time).all()):
        if s.id in mine:
            continue  # המועד שלה כבר מופיע כמבחן שלה
        names = ", ".join([x.name for x in s.subjects] + [x.title for x in s.events])
        items.append({"id": f"slot-{s.id}", "kind": "makeup_general", "type": "makeup_general",
                      "type_label": "מועד השלמה", "title": "מועד השלמה" + (f": {names}" if names else ""),
                      "date": s.date.isoformat(), "time": fmt_time(s.time), "tab": None})

    items.sort(key=lambda x: (x["date"], x.get("time") or ""))
    return items


def board_tabs(st: Student) -> list[dict]:
    """"הכול", כיתת האם ולשונית לכל התמחות של התלמידה (עסקי §5.2.2)."""
    tabs = [{"key": "all", "label": "הכול"}]
    if st.home_class:
        tabs.append({"key": f"{GroupType.home_class.value}-{st.home_class_id}", "label": st.home_class.name})
    for sp in sorted(st.specializations, key=lambda x: x.name):
        tabs.append({"key": f"{GroupType.specialization.value}-{sp.id}", "label": sp.name})
    return tabs
