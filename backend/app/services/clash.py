"""מנוע התנגשויות ועומס (משימות 063, 064, 065, 067, 068). מודול טהור, בלי HTTP.

check(db, date=..., student_ids=..., event_type=..., blocked_before=..., blocked_after=...)
מחזיר רשימת ממצאים. כל ממצא:
    kind: "clash" (דורש אישור) או "load" (אזהרה בלבד)
    subkind: same_day / blocked_existing / blocked_new / load_event / load_makeup
    event_id, title, date, type, group, student_ids, approver_id (המרכזת של האירוע הקיים)
טיוטות, מבוטלים ונדחים לא נספרים. הבדיקה לפי השיוך בפועל (רשימת המשתתפות של כל אירוע).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

from sqlalchemy.orm import Session, selectinload

from ..clock import today
from . import app_settings
from ..models import (
    EXAM_TYPES, Event, EventStatus, EventType, MakeupRequest, MakeupSlot, MRStatus, Debt, SlotStatus,
)
from .groups import group_name, participant_ids
from .school_calendar import SchoolDays

ACTIVE = (EventStatus.published, EventStatus.pending_approval)
WINDOW = 45


@dataclass
class Finding:
    kind: str
    subkind: str
    event_id: int | None
    title: str
    date: date
    type: str
    group: str
    student_ids: list[int] = field(default_factory=list)
    approver_id: int | None = None
    owner_name: str | None = None
    slot_id: int | None = None

    def as_dict(self):
        d = asdict(self)
        d["date"] = self.date.isoformat()
        return d


SUBKIND_LABEL = {
    "same_day": "מבחן נוסף באותו יום",
    "blocked_existing": "בימים החסומים של מבחן אחר",
    "blocked_new": "הימים החסומים של המבחן החדש מכסים מבחן קיים",
    "load_event": "עומס: אירוע נוסף באותו יום",
    "load_makeup": "עומס: מבחן השלמה באותו יום",
}


def _load_events(db: Session, d: date, exclude: set[int], overrides: dict[int, date]) -> list[Event]:
    lo, hi = d - timedelta(days=WINDOW), d + timedelta(days=WINDOW)
    q = db.query(Event).options(selectinload(Event.participants), selectinload(Event.owner)).filter(
        Event.status.in_(ACTIVE))
    evs = q.filter(Event.date.between(lo, hi)).all()
    ids = {e.id for e in evs}
    extra = [i for i in overrides if i not in ids]
    if extra:
        evs += q.filter(Event.id.in_(extra)).all()
    return [e for e in evs if e.id not in exclude]


def check(db: Session, *, date: date, student_ids: set[int], event_type: EventType, blocked_before: int = 0,
          blocked_after: int = 0, exclude_event_ids: set[int] | None = None,
          overrides: dict[int, date] | None = None, sd: SchoolDays | None = None,
          events_cache: list[Event] | None = None) -> list[Finding]:
    sd = sd or SchoolDays(db)
    overrides = overrides or {}
    exclude = set(exclude_event_ids or ())
    student_ids = set(student_ids)
    if not student_ids:
        return []
    new_is_exam = event_type in EXAM_TYPES
    events = events_cache if events_cache is not None else _load_events(db, date, exclude, overrides)
    out: list[Finding] = []
    d = date
    for e in events:
        if e.id in exclude:
            continue
        ed = overrides.get(e.id, e.date)
        if abs((ed - d).days) > WINDOW:
            continue
        overlap = participant_ids(e) & student_ids
        if not overlap:
            continue
        e_is_exam = e.type in EXAM_TYPES

        def mk(kind, sub):
            return Finding(kind=kind, subkind=sub, event_id=e.id, title=e.title, date=ed, type=e.type.value,
                           group=group_name(db, e.group_type, e.group_id), student_ids=sorted(overlap),
                           approver_id=e.owner_id, owner_name=e.owner.full_name if e.owner else None)

        if new_is_exam and e_is_exam:
            if ed == d:
                out.append(mk("clash", "same_day"))
                continue
            # בימים החסומים של המבחן הקיים
            if d < ed and e.blocked_before and sd.between(d, ed) <= e.blocked_before:
                out.append(mk("clash", "blocked_existing"))
                continue
            if d > ed and e.blocked_after and sd.between(ed + timedelta(days=1), d + timedelta(days=1)) <= e.blocked_after:
                out.append(mk("clash", "blocked_existing"))
                continue
            # בדיקה הפוכה: הימים החסומים של המבחן החדש מכסים מבחן קיים
            if ed < d and blocked_before and sd.between(ed, d) <= blocked_before:
                out.append(mk("clash", "blocked_new"))
                continue
            if ed > d and blocked_after and sd.between(d + timedelta(days=1), ed + timedelta(days=1)) <= blocked_after:
                out.append(mk("clash", "blocked_new"))
                continue
        elif (new_is_exam or e_is_exam) and ed == d:
            out.append(mk("load", "load_event"))
    if new_is_exam:
        rows = (db.query(MakeupRequest, Debt, MakeupSlot)
                .join(Debt, Debt.id == MakeupRequest.debt_id)
                .join(MakeupSlot, MakeupSlot.id == MakeupRequest.slot_id)
                .filter(MakeupRequest.status.in_([MRStatus.assigned, MRStatus.pending_assignment]),
                        MakeupSlot.date == d, MakeupSlot.status != SlotStatus.cancelled,
                        Debt.student_id.in_(student_ids)).all())
        by_slot: dict[int, list[int]] = {}
        for _r, debt, slot in rows:
            by_slot.setdefault(slot.id, []).append(debt.student_id)
        for slot_id, sids in by_slot.items():
            out.append(Finding(kind="load", subkind="load_makeup", event_id=None, title="מועד השלמה", date=d,
                               type="makeup", group="", student_ids=sorted(set(sids)), slot_id=slot_id))
    return out


def has_clash(findings: list[Finding]) -> bool:
    return any(f.kind == "clash" for f in findings)


# ---------------- ציון עומס ----------------

def load_by_day(db: Session, start: date, end: date, student_ids: set[int],
                exclude_event_ids: set[int] | None = None) -> dict[date, int]:
    """ציון עומס לכל יום ולקבוצת תלמידות: מבחן = 2 לכל תלמידה, אירוע אחר או מבחן השלמה = 1."""
    exclude = set(exclude_event_ids or ())
    scores: dict[date, int] = {}
    if not student_ids:
        return scores
    evs = db.query(Event).options(selectinload(Event.participants)).filter(
        Event.status.in_(ACTIVE), Event.date.between(start, end)).all()
    for e in evs:
        if e.id in exclude:
            continue
        n = len(participant_ids(e) & student_ids)
        if n:
            scores[e.date] = scores.get(e.date, 0) + n * (2 if e.type in EXAM_TYPES else 1)
    rows = (db.query(MakeupSlot.date, Debt.student_id)
            .join(MakeupRequest, MakeupRequest.slot_id == MakeupSlot.id)
            .join(Debt, Debt.id == MakeupRequest.debt_id)
            .filter(MakeupSlot.date.between(start, end), MakeupSlot.status != SlotStatus.cancelled,
                    MakeupRequest.status.in_([MRStatus.assigned, MRStatus.pending_assignment]),
                    Debt.student_id.in_(student_ids)).all())
    for d, _sid in rows:
        scores[d] = scores.get(d, 0) + 1
    return scores


def load_level(score: int, n_students: int) -> int:
    """0 = פנוי, 1 = עומס קל, 2 = בינוני, 3 = כבד."""
    if score <= 0 or n_students <= 0:
        return 0
    ratio = score / n_students
    if ratio < 0.5:
        return 1
    if ratio < 2:
        return 2
    return 3


def load_score(db: Session, d: date, student_ids: set[int]) -> int:
    return load_by_day(db, d, d, student_ids).get(d, 0)


# ---------------- מועדים חלופיים ----------------

def alternatives(db: Session, *, target: date, student_ids: set[int], event_type: EventType, blocked_before: int = 0,
                 blocked_after: int = 0, exclude_event_ids: set[int] | None = None, allowed=None,
                 count: int | None = None) -> list[dict]:
    """alternatives.count תאריכים קרובים בלי התנגשות ובלי ימים חסומים, ממוינים לפי עומס.

    החיפוש עד alternatives.window_school_days ימי לימודים לכל כיוון. allowed(d) -> bool לסינון נוסף.
    """
    count = count or app_settings.get("alternatives.count", db)
    sd = SchoolDays(db)
    first_allowed = today() + timedelta(days=1)
    exclude = set(exclude_event_ids or ())
    window = app_settings.get("alternatives.window_school_days", db)
    first, last = sd.add(target, -window), sd.add(target, window)
    # טווח רחב יותר לאירועים, בגלל ימים חסומים של אירועים שמחוץ לחלון
    events = db.query(Event).options(selectinload(Event.participants), selectinload(Event.owner)).filter(
        Event.status.in_(ACTIVE),
        Event.date.between(first - timedelta(days=WINDOW), last + timedelta(days=WINDOW))).all()
    events = [e for e in events if e.id not in exclude]
    found: list[date] = []
    for delta in range(1, max((last - target).days, (target - first).days) + 1):
        for d in (target + timedelta(days=delta), target - timedelta(days=delta)):
            if d < first_allowed or d < first or d > last or not sd.is_school_day(d):
                continue
            if allowed and not allowed(d):
                continue
            f = check(db, date=d, student_ids=student_ids, event_type=event_type, blocked_before=blocked_before,
                      blocked_after=blocked_after, exclude_event_ids=exclude, sd=sd, events_cache=events)
            if not has_clash(f):
                found.append(d)
        if len(found) >= count:
            break
    found = found[:count]
    scores = load_by_day(db, min(found), max(found), student_ids, exclude) if found else {}
    res = [{"date": d.isoformat(), "load": scores.get(d, 0),
            "level": load_level(scores.get(d, 0), len(student_ids))} for d in found]
    res.sort(key=lambda x: (x["load"], abs((date.fromisoformat(x["date"]) - target).days)))
    return res
