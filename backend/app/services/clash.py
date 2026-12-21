"""מנוע התנגשויות ועומס (משימות 063–065 / Issue #146, ו-067–068). מודול טהור: בלי HTTP, ולא כותב למסד.

אפיון: עסקי §8.1 · טכנולוגי §5.2 · UML §12 (BR-02, BR-03, BR-07).

ממשק
----
    proposed = ProposedEvent(date=d, student_ids={...}, type=EventType.internal_exam,
                             blocked_before=2, blocked_after=1)
    findings = check(db, proposed)            # רשימת Finding
    has_clash(findings)                       # יש ממצא שדורש אישור?
    load_score(db, d, student_ids)            # ציון עומס ליום ולקבוצת תלמידות
    load_by_day(db, start, end, student_ids)  # ציון עומס לכל יום בטווח (הלוח הצבוע)
    expected_by_day(db, days, ...)            # מה יקרה בכל יום (הלוח הצבוע)
    events_by_day(db, start, end, ids)        # מספר האירועים של המשתתפות בכל יום
    alternatives(db, ...)                     # מועדים חלופיים (§5.3)

כללים (לכל אירוע קיים E בסטטוס published או pending_approval שיש לו משתתפת משותפת עם המוצע;
טיוטות, נדחים, שפג תוקפם ומבוטלים לא נספרים):

    | subkind          | מתי                                                          | kind  | מאשרת      |
    |------------------|--------------------------------------------------------------|-------|------------|
    | same_day         | שני מבחנים באותו יום (השעות חופפות, או שלאחד מהם אין שעה ומשך) | clash | בעלת E     |
    | same_day_ok      | שני מבחנים באותו יום שהשעות שלהם לא חופפות (U3 #186)          | load  | – (אזהרה) |
    | blocked_existing | המבחן המוצע בימים החסומים (לפני/אחרי) של מבחן קיים E         | clash | בעלת E     |
    | blocked_new      | הימים החסומים של המבחן המוצע מכסים מבחן קיים E               | clash | בעלת E     |
    | load_event       | מבחן מול הגשה / פרויקט / טיול / פעילות באותו יום (בשני הכיוונים) | load  | – (אזהרה) |
    | load_makeup      | מבחן מול מועד השלמה שהתלמידה שובצה אליו (בקשה placed)         | load  | – (אזהרה) |

- שני מבחנים באותו יום (U3, הצעת אפיון 18.12 §2): אם לשניהם יש שעת התחלה ומשך משוער, והטווחים
  [שעה, שעה + משך) לא חופפים – תלמידה יכולה לעשות את שניהם, וזו אזהרת עומס בלבד. בלי משך לאחד מהם –
  התנגשות, כמו קודם (החלטה 611).
- הבדיקה לפי השיוך בפועל: רשימת המשתתפות של כל אירוע (event_participants, בלי הוצאה ידנית ובלי הוספה
  שממתינה לאישור). כך תלמידה בכיתת אם ובהתמחות נבדקת מול האירועים של שתיהן.
- ימים חסומים נספרים בימי לימודים (טבלת school_days, ordinal): "המוצע בתוך החסימה של E" הוא
  E.ord - E.before ≤ d.ord ≤ E.ord + E.after, וההפוך d.ord - before ≤ E.ord ≤ d.ord + after.
- מימוש (§5.2): שאילתת SQL אחת עם JOIN על event_participants ו-school_days מחזירה רק את האירועים
  הרלוונטיים, והסיווג נעשה בפונקציה טהורה אחת (classify), שמשמשת גם את המסלול ה"יבש" (overrides /
  events_cache) של השרשרת והמועדים החלופיים.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from datetime import time as Time
from typing import TYPE_CHECKING, Any

from sqlalchemy import Integer, and_, any_, bindparam, distinct, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session, selectinload

from ..clock import today
from ..models import (
    EXAM_TYPES, Debt, Event, EventParticipant, EventStatus, EventType, GroupType, MakeupRequest, MakeupSlot,
    MRStatus, SchoolDay, SlotStatus, User,
)
from . import app_settings
from .groups import group_name, participant_ids
from .school_calendar import SchoolDays

if TYPE_CHECKING:
    from collections.abc import Callable

# אירועים שנספרים (טכנולוגי §5.2). טיוטה, נדחה, עבר הזמן ובוטל – לא.
ACTIVE = (EventStatus.published, EventStatus.pending_approval)
# בקשות השלמה שנספרות כעומס: רק "שובצה" (עסקי §8.1 "מועד השלמה שהתלמידה שובצה אליו"; החלטה 232)
PLACED = (MRStatus.placed,)
# טווח בימים קלנדריים לאירועים שאין להם ordinal (מחוץ לחלון school_days או ביום שאינו יום לימודים),
# ולמסלול ה"יבש" עם events_cache (החלטה 233)
WINDOW = 45

CLASH, LOAD = "clash", "load"

SUBKIND_LABEL = {
    "same_day": "מבחן נוסף באותו יום",
    "same_day_ok": "מבחן נוסף באותו יום, בשעות אחרות",
    "blocked_existing": "בימים החסומים של מבחן אחר",
    "blocked_new": "הימים החסומים של המבחן החדש מכסים מבחן קיים",
    "load_event": "עומס: אירוע נוסף באותו יום",
    "load_makeup": "עומס: מבחן השלמה באותו יום",
}


# ---------------- קלט ופלט ----------------

@dataclass(frozen=True)
class ProposedEvent:
    """האירוע המוצע (טכנולוגי §5.2 "קלט"): תאריך, משתתפות, סוג וימים חסומים.

    event_id – כשבודקים אירוע קיים (שינוי מועד, בדיקה חוזרת), כדי שלא יתנגש בעצמו.
    time / duration_minutes – שעת ההתחלה והמשך המשוער (U3): שני מבחנים באותו יום בשעות שלא חופפות מותרים.
    """
    date: date
    student_ids: frozenset[int]
    type: EventType
    blocked_before: int = 0
    blocked_after: int = 0
    event_id: int | None = None
    time: Time | None = None
    duration_minutes: int | None = None

    def __init__(self, date: date, student_ids: Iterable[int], type: EventType | str, blocked_before: int = 0,
                 blocked_after: int = 0, event_id: int | None = None, time: Time | None = None,
                 duration_minutes: int | None = None) -> None:
        object.__setattr__(self, "date", date)
        object.__setattr__(self, "student_ids", frozenset(student_ids))
        object.__setattr__(self, "type", EventType(type))
        object.__setattr__(self, "blocked_before", max(int(blocked_before or 0), 0))
        object.__setattr__(self, "blocked_after", max(int(blocked_after or 0), 0))
        object.__setattr__(self, "event_id", event_id)
        object.__setattr__(self, "time", time)
        object.__setattr__(self, "duration_minutes", duration_minutes or None)

    @classmethod
    def from_event(cls, event: Event, *, on_date: date | None = None,
                   student_ids: Iterable[int] | None = None) -> ProposedEvent:
        """אירוע קיים כאירוע מוצע (אפשר בתאריך אחר או עם רשימת משתתפות אחרת)."""
        return cls(date=on_date or event.date,
                   student_ids=participant_ids(event) if student_ids is None else student_ids,
                   type=event.type, blocked_before=event.blocked_before or 0,
                   blocked_after=event.blocked_after or 0, event_id=event.id, time=event.time,
                   duration_minutes=event.duration_minutes)

    @property
    def is_exam(self) -> bool:
        return self.type in EXAM_TYPES


@dataclass
class Finding:
    """ממצא אחד. kind: "clash" (דורש אישור) או "load" (אזהרה בלבד).

    event_id / title / date / type / group – האירוע הקיים (במועד השלמה: event_id=None ו-slot_id).
    student_ids – התלמידות המושפעות (המשותפות). approver_id – מי צריכה לאשר: בעלת האירוע הקיים, שהיא גם
    זו שהגדירה את החסימה (החלטה 7). בעומס אין מאשרת (None). owner_name – שם בעלת האירוע הקיים.
    """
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

    @property
    def requires_approval(self) -> bool:
        return self.kind == CLASH

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["date"] = self.date.isoformat()
        return d


@dataclass(frozen=True)
class Existing:
    """אירוע קיים כפי שהמנוע רואה אותו (שורה מהשאילתה, או Event במסלול ה"יבש")."""
    id: int
    title: str
    type: EventType
    date: date
    blocked_before: int
    blocked_after: int
    group_type: GroupType
    group_id: int | None
    owner_id: int | None
    owner_name: str | None
    student_ids: frozenset[int]
    time: Time | None = None
    duration_minutes: int | None = None

    @classmethod
    def of(cls, e: Event, on_date: date | None = None) -> Existing:
        return cls(id=e.id, title=e.title, type=e.type, date=on_date or e.date, blocked_before=e.blocked_before or 0,
                   blocked_after=e.blocked_after or 0, group_type=e.group_type, group_id=e.group_id,
                   owner_id=e.owner_id, owner_name=e.owner.full_name if e.owner else None,
                   student_ids=frozenset(participant_ids(e)), time=e.time, duration_minutes=e.duration_minutes)


MAX_ID = 2**31 - 1  # הערך הגבוה ביותר בעמודת integer של PostgreSQL


def _among(col: Any, ids: Iterable[int]) -> Any:
    """col = ANY(:מערך) – פרמטר אחד במקום אלף (IN עם 1,000 תלמידות מאט את השאילתה).
    מזהה שלא נכנס ל-integer לא קיים ממילא, ולא נשלח (אחרת השאילתה נופלת, FIX68)."""
    return col == any_(bindparam(None, sorted(i for i in ids if 0 < i <= MAX_ID), type_=ARRAY(Integer)))


# ---------------- הסיווג (פונקציה טהורה) ----------------

def hours_overlap(t1: Time | None, dur1: int | None, t2: Time | None, dur2: int | None) -> bool:
    """האם שני מבחנים באותו יום חופפים בשעות (U3). בלי שעה או בלי משך לאחד מהם – נחשב חופף (החלטה 611).

    הטווחים חצי-פתוחים: מבחן שמסתיים ב-10:00 לא חופף למבחן שמתחיל ב-10:00.
    """
    if not (t1 and t2 and dur1 and dur2):
        return True
    base = date(2000, 1, 1)
    s1, s2 = datetime.combine(base, t1), datetime.combine(base, t2)
    return s1 < s2 + timedelta(minutes=dur2) and s2 < s1 + timedelta(minutes=dur1)


def classify(p: ProposedEvent, e: Existing, sd: SchoolDays) -> str | None:
    """הכלל של §5.2 לזוג (מוצע, קיים), בלי לבדוק משתתפות. מחזיר subkind או None.

    החסימה בימי לימודים: sd.between סופרת ימי לימודים בטווח חצי-פתוח, כך שכשהתאריכים ימי לימודים
    התוצאה שווה להפרש ה-ordinal.
    """
    d, ed = p.date, e.date
    e_is_exam = e.type in EXAM_TYPES
    if p.is_exam and e_is_exam:
        if ed == d:
            if hours_overlap(p.time, p.duration_minutes, e.time, e.duration_minutes):
                return "same_day"
            return "same_day_ok"
        # המוצע בתוך החסימה של E: E.ord - E.before ≤ d.ord ≤ E.ord + E.after
        if d < ed and e.blocked_before and sd.between(d, ed) <= e.blocked_before:
            return "blocked_existing"
        if d > ed and e.blocked_after and sd.between(ed + timedelta(days=1), d + timedelta(days=1)) <= e.blocked_after:
            return "blocked_existing"
        # בדיקה הפוכה – E בתוך החסימה של המוצע: d.ord - before ≤ E.ord ≤ d.ord + after
        if ed < d and p.blocked_before and sd.between(ed, d) <= p.blocked_before:
            return "blocked_new"
        if ed > d and p.blocked_after and sd.between(d + timedelta(days=1), ed + timedelta(days=1)) <= p.blocked_after:
            return "blocked_new"
        return None
    if (p.is_exam or e_is_exam) and ed == d:
        return "load_event"
    return None


GroupNames = dict[tuple[GroupType, int | None], str]


def _finding(db: Session, sub: str, e: Existing, overlap: set[int], names: GroupNames) -> Finding:
    """names – מטמון שמות הקבוצות (group_name ניגשת למסד), משותף לכל הימים במסלול ה"יבש" (FIX74)."""
    kind = LOAD if sub.startswith("load") or sub == "same_day_ok" else CLASH
    key = (e.group_type, e.group_id)
    if key not in names:
        names[key] = group_name(db, e.group_type, e.group_id)
    return Finding(kind=kind, subkind=sub, event_id=e.id, title=e.title, date=e.date, type=e.type.value,
                   group=names[key], student_ids=sorted(overlap),
                   approver_id=e.owner_id if kind == CLASH else None, owner_name=e.owner_name)


# ---------------- שליפת המועמדים ----------------

def _ordinal_bounds(sd: SchoolDays, d: date) -> tuple[int, int] | None:
    """(a, b): ה-ordinal של יום הלימודים הראשון מ-d והלאה, ושל האחרון עד d. ביום לימודים a = b = d.ord.

    None אם d מחוץ לחלון של school_days.
    """
    o = sd.ordinal(d)
    if o is not None:
        return o, o
    a, b = sd.ordinal(sd.add(d, 1)), sd.ordinal(sd.add(d, -1))
    if a is None or b is None:
        return None
    return a, b


def _query_existing(db: Session, p: ProposedEvent, exclude: set[int], sd: SchoolDays) -> list[Existing]:
    """שאילתה אחת (טכנולוגי §5.2): events ⋈ event_participants ⋈ school_days (⟕ users לשם הבעלים).

    התנאים ב-ordinal מחזירים בדיוק את האירועים שעשויים להתנגש או ליצור עומס; אירוע בלי ordinal נשלף
    לפי טווח קלנדרי ונבדק אחר כך ב-classify.
    """
    d = p.date
    o = SchoolDay.ordinal
    conds = [Event.date == d]  # אותו יום: התנגשות בין מבחנים, או עומס מול אירוע מסוג אחר
    if p.is_exam:
        near = Event.date.between(d - timedelta(days=WINDOW), d + timedelta(days=WINDOW))
        bounds = _ordinal_bounds(sd, d)
        if bounds is None:
            blocked = near
        else:
            a, b = bounds
            parts = [
                and_(Event.date > d, Event.blocked_before > 0, o - a <= Event.blocked_before),
                and_(Event.date < d, Event.blocked_after > 0, b - o <= Event.blocked_after),
                and_(o.is_(None), near),
            ]
            if p.blocked_before:
                parts.append(and_(Event.date < d, o >= a - p.blocked_before))
            if p.blocked_after:
                parts.append(and_(Event.date > d, o <= b + p.blocked_after))
            blocked = or_(*parts)
        conds.append(and_(Event.type.in_(EXAM_TYPES), blocked))
    # קודם האירועים הרלוונטיים (events ⋈ school_days, כמה עשרות שורות), ורק אז המשתתפות שלהם. MATERIALIZED
    # מבטיח את הסדר הזה גם כשלמתכנן אין סטטיסטיקה עדכנית, כך שלא נסרקות כל שורות המשתתפות בשנה
    ev = select(Event.id).outerjoin(SchoolDay, SchoolDay.date == Event.date).where(
        Event.status.in_(ACTIVE), or_(*conds))
    if exclude:
        ev = ev.where(Event.id.not_in(exclude))
    cand = ev.cte("candidates").prefix_with("MATERIALIZED")
    stmt = (
        select(Event.id, Event.title, Event.type, Event.date, Event.blocked_before, Event.blocked_after,
               Event.time, Event.duration_minutes, Event.group_type, Event.group_id, Event.owner_id, User.full_name,
               EventParticipant.student_id)
        .select_from(cand)
        .join(Event, Event.id == cand.c.id)
        .join(EventParticipant, EventParticipant.event_id == Event.id)
        .outerjoin(User, User.id == Event.owner_id)
        .where(_among(EventParticipant.student_id, p.student_ids),
               EventParticipant.manually_excluded.is_(False),
               EventParticipant.pending_add.is_(False))
    )
    rows: dict[int, dict[str, Any]] = {}
    for r in db.execute(stmt):
        cur = rows.get(r.id)
        if cur is None:
            cur = rows[r.id] = {
                "id": r.id, "title": r.title, "type": EventType(r.type), "date": r.date,
                "blocked_before": r.blocked_before or 0, "blocked_after": r.blocked_after or 0,
                "group_type": GroupType(r.group_type), "group_id": r.group_id, "owner_id": r.owner_id,
                "owner_name": r.full_name, "student_ids": set(), "time": r.time,
                "duration_minutes": r.duration_minutes}
        cur["student_ids"].add(r.student_id)
    out = []
    for v in sorted(rows.values(), key=lambda x: (x["date"], x["id"])):
        v["student_ids"] = frozenset(v["student_ids"])
        out.append(Existing(**v))
    return out


def _makeup_findings(db: Session, p: ProposedEvent) -> list[Finding]:
    """מבחן רגיל מול מועד השלמה שהתלמידה שובצה אליו – עומס (§8.1)."""
    rows = db.execute(
        select(MakeupSlot.id, Debt.student_id)
        .join(MakeupRequest, MakeupRequest.slot_id == MakeupSlot.id)
        .join(Debt, Debt.id == MakeupRequest.debt_id)
        .where(MakeupRequest.status.in_(PLACED), MakeupSlot.date == p.date,
               MakeupSlot.status != SlotStatus.cancelled, _among(Debt.student_id, p.student_ids))).all()
    by_slot: dict[int, set[int]] = {}
    for slot_id, sid in rows:
        by_slot.setdefault(slot_id, set()).add(sid)
    return [Finding(kind=LOAD, subkind="load_makeup", event_id=None, title="מועד השלמה", date=p.date, type="makeup",
                    group="", student_ids=sorted(sids), slot_id=slot_id) for slot_id, sids in sorted(by_slot.items())]


# ---------------- הבדיקה ----------------

def check(db: Session, proposed: ProposedEvent | None = None, *, exclude_event_ids: set[int] | None = None,
          overrides: dict[int, date] | None = None, sd: SchoolDays | None = None,
          events_cache: list[Event] | None = None, existing_cache: list[Existing] | None = None,
          group_names: GroupNames | None = None, **legacy: Any) -> list[Finding]:
    """בודק אירוע מוצע מול כל האירועים הפעילים ומועדי ההשלמה, ומחזיר רשימת ממצאים (התנגשויות ועומסים).

    proposed – האירוע המוצע (ProposedEvent). לא כותבת כלום למסד.
    exclude_event_ids – אירועים שלא נבדקים מולם (בנוסף ל-proposed.event_id).
    overrides – {event_id: תאריך}: תחזית "על יבש" – אירועים קיימים נבדקים כאילו הוזזו (שרשרת החלפות).
    sd – מחשבון ימי לימודים קיים (כדי לא לטעון את הלוח שוב בלולאה).
    events_cache – אירועים (Event) שכבר נטענו – אותה רשימה לכל הבדיקות (סנכרון אחרי שינוי בלוח).
    existing_cache – כמו events_cache, אבל Existing שכבר נבנו פעם אחת (מועדים חלופיים והלוח הצבוע,
      _events_around). מסלול מהיר: בלי לבנות מחדש Existing מאובייקטי ORM בכל יום (FIX74, החלטה 1460).
    group_names – מטמון שמות קבוצות לממצאים, משותף לכמה קריאות (אותו מסלול).

    תאימות: הקריאה הישנה עם מילות מפתח (date=, student_ids=, event_type=, blocked_before=, blocked_after=)
    עדיין נתמכת (החלטה 230).
    """
    if proposed is None:
        proposed = ProposedEvent(date=legacy.pop("date"), student_ids=legacy.pop("student_ids"),
                                 type=legacy.pop("event_type"), blocked_before=legacy.pop("blocked_before", 0),
                                 blocked_after=legacy.pop("blocked_after", 0))
    if legacy:
        raise TypeError(f"check() got unexpected arguments: {sorted(legacy)}")
    if not proposed.student_ids:
        return []
    sd = sd or SchoolDays(db)
    overrides = overrides or {}
    exclude = set(exclude_event_ids or ())
    if proposed.event_id is not None:
        exclude.add(proposed.event_id)
    students = set(proposed.student_ids)

    existing: list[Existing]
    if existing_cache is not None:
        # המסלול ה"יבש" עם Existing מוכנים: רק סינון לפי התאריך, ותאריך חדש לאירוע שזז. זוג שאינו שני
        # מבחנים נותן ממצא רק באותו יום (classify), ולכן אירועים בימים אחרים מדולגים כבר כאן
        d = proposed.date
        existing = [x for x in ((replace(e, date=overrides[e.id]) if e.id in overrides else e)
                                for e in existing_cache if e.id not in exclude)
                    if x.date == d or (proposed.is_exam and x.type in EXAM_TYPES
                                       and abs((x.date - d).days) <= WINDOW)]
    elif events_cache is not None:
        # המסלול ה"יבש" עם רשימה שכבר נטענה (מועדים חלופיים)
        existing = [x for x in (Existing.of(e, overrides.get(e.id, e.date)) for e in events_cache
                                if e.id not in exclude)
                    if abs((x.date - proposed.date).days) <= WINDOW]
    elif overrides:
        # השאילתה לכל מה שלא זז, ואת האירועים שזזו בודקים בתאריך החדש (שרשרת החלפות)
        moved = (db.query(Event).options(selectinload(Event.participants), selectinload(Event.owner))
                 .filter(Event.id.in_(list(overrides)), Event.status.in_(ACTIVE)).all())
        existing = _query_existing(db, proposed, exclude | set(overrides), sd)
        existing += [Existing.of(e, overrides[e.id]) for e in moved if e.id not in exclude]
    else:
        existing = _query_existing(db, proposed, exclude, sd)

    names: GroupNames = {} if group_names is None else group_names
    out: list[Finding] = []
    for e in existing:
        overlap = e.student_ids & students
        if not overlap:
            continue
        sub = classify(proposed, e, sd)
        if sub:
            out.append(_finding(db, sub, e, overlap, names))
    if proposed.is_exam:
        out += _makeup_findings(db, proposed)
    return out


def has_clash(findings: Iterable[Finding]) -> bool:
    """יש ממצא שדורש אישור (התנגשות, לא עומס)."""
    return any(f.kind == CLASH for f in findings)


# ---------------- ציון עומס ----------------

EXAM_POINTS, OTHER_POINTS, MAKEUP_POINTS = 2, 1, 1  # החלטה 5


def load_by_day(db: Session, start: date, end: date, student_ids: set[int],
                exclude_event_ids: set[int] | None = None) -> dict[date, int]:
    """ציון עומס לכל יום בטווח ולקבוצת תלמידות (החלטה 5): מבחן = 2 לכל תלמידה משתתפת, אירוע אחר = 1,
    מבחן השלמה שהתלמידה שובצה אליו = 1. ימים בלי עומס לא מופיעים. אירועים פעילים בלבד.
    """
    exclude = set(exclude_event_ids or ())
    scores: dict[date, int] = {}
    if not student_ids or start > end:
        return scores
    stmt = (
        select(Event.date, Event.type, EventParticipant.student_id)
        .join(EventParticipant, EventParticipant.event_id == Event.id)
        .where(Event.status.in_(ACTIVE), Event.date.between(start, end),
               _among(EventParticipant.student_id, student_ids),
               EventParticipant.manually_excluded.is_(False), EventParticipant.pending_add.is_(False))
    )
    if exclude:
        stmt = stmt.where(Event.id.not_in(exclude))
    for d, typ, _sid in db.execute(stmt):
        scores[d] = scores.get(d, 0) + (EXAM_POINTS if EventType(typ) in EXAM_TYPES else OTHER_POINTS)
    rows = db.execute(
        select(MakeupSlot.date, Debt.student_id)
        .join(MakeupRequest, MakeupRequest.slot_id == MakeupSlot.id)
        .join(Debt, Debt.id == MakeupRequest.debt_id)
        .where(MakeupSlot.date.between(start, end), MakeupSlot.status != SlotStatus.cancelled,
               MakeupRequest.status.in_(PLACED), _among(Debt.student_id, student_ids))).all()
    for d, _sid in rows:
        scores[d] = scores.get(d, 0) + MAKEUP_POINTS
    return scores


def load_level(score: int, n_students: int) -> int:
    """0 = פנוי, 1 = עומס קל, 2 = בינוני, 3 = כבד (החלטה 5: ניקוד חלקי מספר התלמידות).

    הספים באחוזים בטבלת settings (החלטה 401): load.medium_from_percent (ברירת מחדל 50) ו-load.heavy_from_percent (200).
    """
    if score <= 0 or n_students <= 0:
        return 0
    percent = score * 100 / n_students
    if percent < app_settings.get("load.medium_from_percent"):
        return 1
    if percent < app_settings.get("load.heavy_from_percent"):
        return 2
    return 3


def load_score(db: Session, d: date, student_ids: set[int], exclude_event_ids: set[int] | None = None) -> int:
    """ציון העומס של יום אחד לקבוצת תלמידות (ללוח הצבוע ולמיון המועדים החלופיים)."""
    return load_by_day(db, d, d, student_ids, exclude_event_ids).get(d, 0)


# ---------------- לוח עומס צבוע ----------------

def events_by_day(db: Session, start: date, end: date, student_ids: set[int],
                  exclude_event_ids: set[int] | None = None) -> dict[date, int]:
    """כמה אירועים פעילים יש לתלמידות בכל יום בטווח (טכנולוגי §5.2 "מספר האירועים של המשתתפות")."""
    if not student_ids or start > end:
        return {}
    stmt = (
        select(Event.date, func.count(distinct(Event.id)))
        .join(EventParticipant, EventParticipant.event_id == Event.id)
        .where(Event.status.in_(ACTIVE), Event.date.between(start, end),
               _among(EventParticipant.student_id, student_ids),
               EventParticipant.manually_excluded.is_(False), EventParticipant.pending_add.is_(False))
        .group_by(Event.date)
    )
    if exclude_event_ids:
        stmt = stmt.where(Event.id.not_in(exclude_event_ids))
    return {d: n for d, n in db.execute(stmt)}


def _events_around(db: Session, first: date, last: date, exclude: set[int], student_ids: Iterable[int],
                   margin: int = WINDOW) -> list[Existing]:
    """האירועים הפעילים שעשויים להשפיע על ימים ב-[first, last] (כולל ימים חסומים) – למסלול ה"יבש".

    שאילתת Core אחת, בלי אובייקטי ORM (FIX74, החלטה 1460): לכל אירוע רק המשתתפות מתוך student_ids, כי check
    משתמש רק בחיתוך עם התלמידות המוצעות. אירוע בלי משתתפת משותפת לא מוחזר, כי הוא ממילא לא נותן ממצא.
    margin – ימים קלנדריים מעבר לטווח: WINDOW כשהמוצע מבחן (ימים חסומים), 0 כשלא (רק אותו יום נספר).
    """
    sids = func.array_agg(EventParticipant.student_id).label("sids")
    stmt = (
        select(Event.id, Event.title, Event.type, Event.date, Event.blocked_before, Event.blocked_after,
               Event.time, Event.duration_minutes, Event.group_type, Event.group_id, Event.owner_id, User.full_name,
               sids)
        .join(EventParticipant, EventParticipant.event_id == Event.id)
        .outerjoin(User, User.id == Event.owner_id)
        .where(Event.status.in_(ACTIVE),
               Event.date.between(first - timedelta(days=margin), last + timedelta(days=margin)),
               _among(EventParticipant.student_id, student_ids),
               EventParticipant.manually_excluded.is_(False),
               EventParticipant.pending_add.is_(False))
        .group_by(Event.id, User.full_name)
        .order_by(Event.date, Event.id)
    )
    if exclude:
        stmt = stmt.where(Event.id.not_in(exclude))
    return [Existing(id=r.id, title=r.title, type=EventType(r.type), date=r.date,
                     blocked_before=r.blocked_before or 0, blocked_after=r.blocked_after or 0,
                     group_type=GroupType(r.group_type), group_id=r.group_id, owner_id=r.owner_id,
                     owner_name=r.full_name, student_ids=frozenset(r.sids), time=r.time,
                     duration_minutes=r.duration_minutes) for r in db.execute(stmt)]


def expected_by_day(db: Session, days: Iterable[date], *, student_ids: set[int], event_type: EventType,
                    blocked_before: int = 0, blocked_after: int = 0, exclude_event_ids: set[int] | None = None,
                    sd: SchoolDays | None = None, time: Time | None = None,
                    duration_minutes: int | None = None) -> dict[date, str | None]:
    """לכל יום: מה יקרה אם האירוע המוצע ייקבע בו – "clash" (דורש אישור), "load" (אזהרה) או None.

    "סוג ההתנגשות הצפוי" של הלוח הצבוע (טכנולוגי §5.2). אותו סיווג כמו check, במסלול ה"יבש".
    """
    days = sorted(set(days))
    if not days or not student_ids:
        return {d: None for d in days}
    sd = sd or SchoolDays(db)
    exclude = set(exclude_event_ids or ())
    margin = WINDOW if EventType(event_type) in EXAM_TYPES else 0
    cache = _events_around(db, days[0], days[-1], exclude, student_ids, margin)
    names: GroupNames = {}
    out: dict[date, str | None] = {}
    for d in days:
        p = ProposedEvent(date=d, student_ids=student_ids, type=event_type, blocked_before=blocked_before,
                          blocked_after=blocked_after, time=time, duration_minutes=duration_minutes)
        found = check(db, p, exclude_event_ids=exclude, sd=sd, existing_cache=cache, group_names=names)
        out[d] = CLASH if has_clash(found) else (LOAD if found else None)
    return out


# ---------------- מועדים חלופיים ----------------

def alternatives(db: Session, *, target: date, student_ids: set[int], event_type: EventType, blocked_before: int = 0,
                 blocked_after: int = 0, exclude_event_ids: set[int] | None = None,
                 allowed: Callable[[date], bool] | None = None, count: int | None = None,
                 window: int | None = None, time: Time | None = None,
                 duration_minutes: int | None = None) -> list[dict]:
    """מועדים חלופיים (טכנולוגי §5.3): סורקים את כל ימי הלימודים בחלון של ±window ימי לימודים סביב target,
    מסננים ימים עם התנגשות (כולל ימים חסומים) או ש-allowed(d) פוסלת, ממיינים לפי עומס ואז לפי מרחק,
    ומחזירים count. רשימה ריקה = "אין תאריך פנוי בטווח".

    count / window – ברירת מחדל מההגדרות alternatives.count / alternatives.window_school_days.
    לשימוש חוזר: יצירה, שינוי תאריך, בקשה שנדחתה או פקעה, שרשרת שנכשלה (החלטה 402), וההזזה האוטומטית בגלל חג.
    FIX69: במבחן לא מוצע יום "מקרה חריג" (`events.exam_exceptional_weekdays`, ברירת מחדל שישי – החלטות 1060,
    1392). מבחן נקבע בו רק באישור מפורש של המרכזת, ולכן המערכת לא מציעה אותו ולא מזיזה אליו לבד.
    """
    from . import events as ev_svc  # ייבוא מאוחר: services/events משתמש במודול הזה
    count = count or app_settings.get("alternatives.count", db)
    window = window or app_settings.get("alternatives.window_school_days", db)
    sd = SchoolDays(db)
    first_allowed = today() + timedelta(days=1)
    exclude = set(exclude_event_ids or ())
    first, last = max(sd.add(target, -window), first_allowed), sd.add(target, window)
    if first > last:
        return []
    margin = WINDOW if EventType(event_type) in EXAM_TYPES else 0
    cache = _events_around(db, first, last, exclude, student_ids, margin)
    names: GroupNames = {}
    found: list[date] = []
    d = first
    while d <= last:
        if (d != target and sd.is_school_day(d) and (allowed is None or allowed(d))
                and ev_svc.exceptional_day(db, event_type, d) is None):
            p = ProposedEvent(date=d, student_ids=student_ids, type=event_type, blocked_before=blocked_before,
                              blocked_after=blocked_after, time=time, duration_minutes=duration_minutes)
            if not has_clash(check(db, p, exclude_event_ids=exclude, sd=sd, existing_cache=cache,
                                   group_names=names)):
                found.append(d)
        d += timedelta(days=1)
    scores = load_by_day(db, first, last, student_ids, exclude) if found else {}
    found.sort(key=lambda x: (scores.get(x, 0), abs((x - target).days), x))
    return [{"date": x.isoformat(), "load": scores.get(x, 0),
             "level": load_level(scores.get(x, 0), len(student_ids))} for x in found[:count]]
