"""הלוח המרכזי לצוות (E5 #151, עסקי §4, §5.1, §8.1; טכנולוגי §5.2, §10.2 `GET /calendar/central`). החלטות 340–349.

מה בלוח: אירועים מפורסמים וממתינים לאישור (מועד לא סופי – רק של בעלת האירוע או של מי שהקלידה אותו בשמה,
החלטה 405), מועדי השלמה בסימון נפרד עם מספר התלמידות, חגים וחופשות, ואם ביקשו – ציון העומס של כל יום
(אותו ניקוד ואותם ספים של E3: `clash.load_by_day` ו-`clash.load_level`).

רק קריאה: אין כאן כתיבה ואין commit.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session, selectinload

from ..models import (
    ApprovalRequest, Event, EventStatus, GroupType, HomeClass, InstitutionDay, MakeupSlot, MRStatus, Role, SlotStatus, Specialization,
    RequestStatus, Student, StudentStatus, User,
)
from ..security import (
    allowed_groups, bad, can_manage_event, has_role, is_kodesh, is_kodesh_domain, manage_scope, my_specialization_ids, my_subject_ids,
    scope_filter, sees_whole_institution,
)
from . import clash as engine
from .groups import group_students, participant_ids
from .makeup import slot_examinees
from .util import EVENT_STATUS_LABEL, EVENT_TYPE_LABEL, fmt_time

# הטווח הגדול ביותר שאפשר לבקש בבת אחת: תצוגה חודשית היא 6 שבועות (42 ימים), עם מרווח (החלטה 341)
MAX_RANGE_DAYS = 100
# סטטוסים שמופיעים בלוח (עסקי §5.1: "מפורסמים וממתינים"); מועד לא סופי – רק לבעלת האירוע (החלטה 405)
SHOWN = (EventStatus.published, EventStatus.pending_approval, EventStatus.draft)
# מועד השלמה שלא בוטל (פורסם, שונה, התקיים, הושלם) – כמו בלוח של התלמידה (החלטה 242)
# מי נספרת במועד השלמה: מי ששובצה, ומי שבחרה בו ומחכה לאישור (החלטה 343, שאלה ט22). מאז M4 (החלטה 310) "מחכה לאישור" = awaiting_eligibility
SLOT_STUDENTS = (MRStatus.placed, MRStatus.awaiting_eligibility, MRStatus.approved_unpaid)
# טווחי התצוגה של מרכזת (החלטה 342). "all" – כל המוסד
SCOPES = ("all", "mine", "my_students", "my_spec")


@dataclass
class Filters:
    group_type: str | None = None
    group_id: int | None = None
    type: str | None = None
    owner_id: int | None = None
    scope: str = "all"


def coordinator_students(db: Session, user: User) -> set[int]:
    """התלמידות "של" המרכזת: התלמידות הפעילות בקבוצות שבאחריותה (בלי "כל המוסד")."""
    ids: set[int] = set()
    for gt, gid in allowed_groups(db, user):
        if gt == GroupType.institution.value:
            continue
        ids |= {s.id for s in group_students(db, GroupType(gt), gid)}
    return ids


def coordinator_only(user: User) -> bool:
    """מרכזת שאינה גם מזכירה או תפקיד-על: הלוח שלה מוגבל למה שנוגע אליה (STAFF-v6-all, החלטה 1690)."""
    return has_role(user, Role.coordinator) and not sees_whole_institution(user)


def touches_coordinator(db: Session, user: User, e: Event, mine: set[int], specs: set[int], scope, kodesh: bool) -> bool:
    """האם האירוע נוגע למרכזת: (א) אחראית עליו (בעלת האירוע, מחליפה, מקצוע שלה או שהועבר אליה, מי שהקלידה),
    (ב) הוא בהתמחות שלה, (ג) קודש: כיתות אם וכל המוסד, (ד) משתתפות בו תלמידות שלה – גם מבחן של מסלול אחר."""
    if e.typed_by_id == user.id or can_manage_event(db, user, e, scope):
        return True
    if e.group_type == GroupType.specialization and e.group_id in specs:
        return True
    if kodesh and is_kodesh_domain(e):
        return True
    return bool(participant_ids(e) & mine)


def _visible_draft(user: User, e: Event) -> bool:
    return user.id in (e.owner_id, e.typed_by_id)


def _scoped_events(db: Session, user: User, start: date, end: date, f: Filters) -> list[Event]:
    q = (db.query(Event)
         .options(selectinload(Event.participants), selectinload(Event.owner), selectinload(Event.subject))
         .filter(Event.date.between(start, end), Event.status.in_(SHOWN)))
    if f.type:
        q = q.filter(Event.type == f.type)
    if f.group_type:
        q = q.filter(Event.group_type == f.group_type)
        if f.group_id:
            q = q.filter(Event.group_id == f.group_id)
    if f.owner_id:
        q = q.filter(Event.owner_id == f.owner_id)
    coordinator = has_role(user, Role.coordinator)
    if f.scope == "mine" and coordinator:
        # "המבחנים שלי": המקצועות שלה, ואירוע בלי מקצוע – שלה או של מי שהיא מחליפה (scope_filter, החלטה 342)
        q = scope_filter(db, user, q, subject_col=Event.subject_id, owner_col=Event.owner_id)
    evs = [e for e in q.order_by(Event.date, Event.time, Event.id).all()
           if e.status != EventStatus.draft or _visible_draft(user, e)]
    if coordinator_only(user):
        # הגבלה בשרת (לא רק בתצוגה): גם ב-scope=all מרכזת רואה רק אירועים שנוגעים אליה
        mine_all = coordinator_students(db, user)
        specs_all = my_specialization_ids(db, user)
        scope_all = manage_scope(db, user)
        kodesh_all = is_kodesh(user)
        evs = [e for e in evs if touches_coordinator(db, user, e, mine_all, specs_all, scope_all, kodesh_all)]
    if f.scope == "my_students" and coordinator:
        mine = coordinator_students(db, user)
        evs = [e for e in evs if participant_ids(e) & mine or e.owner_id == user.id]
    elif f.scope == "my_spec" and coordinator:
        specs = my_specialization_ids(db, user)
        kodesh = is_kodesh(user)
        evs = [e for e in evs if (e.group_type == GroupType.specialization and e.group_id in specs)
               or (kodesh and e.group_type != GroupType.specialization)]
    return evs


def _group_names(db: Session) -> tuple[dict[int, str], dict[int, Specialization]]:
    homes = {h.id: h.name for h in db.query(HomeClass).all()}
    specs = {s.id: s for s in db.query(Specialization).all()}
    return homes, specs


def _movable_ids(db: Session, user: User, events: list[Event]) -> set[int]:
    """U7 (#446): אילו אירועים המשתמשת יכולה לגרור בלוח ליום אחר. אותם תנאים של שינוי תאריך
    (`POST /events/{id}/change-date`): אירוע שפורסם, שהיא רשאית לנהל (`can_manage_event`), ובלי בקשת אישור
    פתוחה שנועלת אותו. רק סימון לתצוגה – השרת בודק שוב בשינוי עצמו."""
    published = [e for e in events if e.status == EventStatus.published]
    if not published:
        return set()
    locked = {eid for (eid,) in db.query(ApprovalRequest.event_id).filter(
        ApprovalRequest.event_id.in_([e.id for e in published]), ApprovalRequest.status == RequestStatus.pending)}
    scope = manage_scope(db, user)
    return {e.id for e in published if e.id not in locked and can_manage_event(db, user, e, scope)}


def _event_item(e: Event, homes: dict[int, str], specs: dict[int, Specialization], can_move: bool = False) -> dict:
    """פרטי תכנון בלבד (בלי הערות פנימיות, קבצים ושמות תלמידות – הם בדף האירוע, לפי full_event_view)."""
    color = None
    if e.group_type == GroupType.institution:
        group = "כל המוסד"
    elif e.group_type == GroupType.home_class:
        group = homes.get(e.group_id or 0, "")
    else:
        sp = specs.get(e.group_id or 0)
        group, color = (sp.name, sp.color) if sp else ("", None)
    return {
        "id": e.id, "type": e.type.value, "type_label": EVENT_TYPE_LABEL[e.type.value], "title": e.title,
        "subject": e.subject.name if e.subject else None,
        "date": e.date.isoformat(), "time": fmt_time(e.time), "duration_minutes": e.duration_minutes,
        "group_type": e.group_type.value, "group_id": e.group_id, "group": group, "color": color,
        "status": e.status.value, "status_label": EVENT_STATUS_LABEL[e.status.value],
        "students_count": len(participant_ids(e)), "partial_class": e.partial_class,
        "owner": {"id": e.owner.id, "name": e.owner.full_name},
        "moved": e.moved, "fixed": e.fixed, "blocked_before": e.blocked_before, "blocked_after": e.blocked_after,
        "can_move": can_move,
    }


def _sessions(db: Session, start: date, end: date, user: User | None = None) -> list[dict]:
    out = []
    only = user is not None and coordinator_only(user)
    mine = coordinator_students(db, user) if only else set()
    my_subjects = my_subject_ids(db, user) if only else set()
    rows = (db.query(MakeupSlot).filter(MakeupSlot.date.between(start, end), MakeupSlot.status != SlotStatus.cancelled)
            .order_by(MakeupSlot.date, MakeupSlot.time, MakeupSlot.id).all())
    for s in rows:
        examinees = slot_examinees(db, s, SLOT_STUDENTS, detailed=only)
        if only:
            # מועד השלמה: רק אם תלמידה שלה משובצת בו או שהמקצוע שלו שלה
            ids = {r.debt.student_id for r in examinees}
            if not (ids & mine or {x.id for x in s.subjects} & my_subjects):
                continue
        out.append({"id": s.id, "date": s.date.isoformat(), "time": fmt_time(s.time), "status": s.status.value,
                    "subjects": [x.name for x in s.subjects] + [x.title for x in s.events],
                    "students": len(examinees)})
    return out


def load_population(db: Session, user: User, f: Filters) -> set[int]:
    """על אילו תלמידות מחושב העומס (החלטה 344): קבוצה שנבחרה בסינון – התלמידות שלה;
    אחרת מרכזת – התלמידות שלה; מזכירות ותפקיד-על – כל התלמידות הפעילות."""
    if f.group_type:
        gt = GroupType(f.group_type)
        if gt == GroupType.institution or f.group_id:
            return {s.id for s in group_students(db, gt, None if gt == GroupType.institution else f.group_id)}
    if has_role(user, Role.coordinator):
        return coordinator_students(db, user)
    return {sid for (sid,) in db.query(Student.id).filter(Student.status == StudentStatus.active)}


def central(db: Session, user: User, start: date, end: date, f: Filters, with_load: bool = False) -> dict:
    if end < start:
        bad("תאריך הסיום לפני תאריך ההתחלה")
    if (end - start).days > MAX_RANGE_DAYS:
        bad(f"אפשר להציג עד {MAX_RANGE_DAYS} ימים בבת אחת")
    if f.scope not in SCOPES:
        bad("סינון לא מוכר")
    if f.group_type and f.group_type not in {g.value for g in GroupType}:
        bad("סוג קבוצה לא מוכר")
    homes, specs = _group_names(db)
    scoped = _scoped_events(db, user, start, end, f)
    movable = _movable_ids(db, user, scoped)
    events = [_event_item(e, homes, specs, e.id in movable) for e in scoped]
    holidays = [{"date": d.date.isoformat(), "name": d.name, "type": d.type.value}
                for d in db.query(InstitutionDay).filter(InstitutionDay.date.between(start, end))
                .order_by(InstitutionDay.date).all()]
    load = None
    if with_load:
        ids = load_population(db, user, f)
        scores = engine.load_by_day(db, start, end, ids)
        load = {d.isoformat(): {"score": v, "level": engine.load_level(v, len(ids))} for d, v in sorted(scores.items())}
    return {"events": events, "makeup_sessions": _sessions(db, start, end, user), "holidays": holidays, "load": load}
