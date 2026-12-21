"""ייבוא לוח המבחנים מ-Google Sheets (E8, #157: משימות 080, 081) ודוח ההתנגשויות אחריו.

אפיון: עסקי §5.1.7 · טכנולוגי §8.4, §9 · UML F12. החלטות 555–564.

- בלי חיבור ל-Google API (טכנולוגי §8.4): המזכירות מורידות את הגיליון כ-XLSX או CSV ומעלות אותו לתשתית
  הייבוא הרגילה (`services/importer.py`, התבנית "board"). מבנה הקובץ האמיתי עוד לא ידוע (⏳ עסקי §5.1.7.7),
  ולכן העמודות הן התבנית שלנו (`GET /api/imports/templates/board.xlsx`).
- כל שורה עוברת את אותה בדיקה כמו טופס האירוע (E1): `EventIn` → `normalize_fields` → `_validate_scope` (בשם
  המרכזת ששויכה) → יום לימודים. שורה שלא עוברת – "שגיאה" בתצוגה המקדימה, ולא נשמרת.
- שיוך למרכזת: לפי המקצוע (שם מדויק), ואחרת לפי ההתמחות; כיתת אם וכל המוסד – אחראית הקודש. שיוך לא ידוע או
  לא חד-משמעי – "לא זוהתה", והשורה עוברת לתור המזכירות, שם המזכירה בוחרת מרכזת (`resolve`).
- אירוע מיובא: מקור "ייבוא", "גמיש" (חוץ ממבחן חיצוני), `owner_id` = המרכזת, `typed_by_id` = המזכירה, ומתפרסם
  דרך `events.publish(notify_students=False)` – בלי התראות לתלמידות.
- אחרי השמירה רצה בדיקת התנגשויות (מנוע E2) על כל האירועים המיובאים. התנגשויות לא חוסמות: נרשמות ב-`clashes`
  עם `import_id` ו-`resolved=false` (הדגל "התנגשות לא מטופלת", F12), כל מרכזת מקבלת הודעה אחת בסיכום היומי על
  ההתנגשויות שלה, והמזכירה שייבאה מקבלת קישור לדוח. הדגל יורד ב"השאר כך", או כשהאירוע הוזז או בוטל.
"""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from ..clock import today
from ..models import (
    EXAM_TYPES, Clash, Event, EventSource, EventStatus, EventType, GroupType, HomeClass, ImportJob, ImportRow,
    Role, Specialization, Subject, User,
)
from ..security import bad
from . import bus
from . import clash as engine
from . import events as svc
from .groups import build_participants, group_name
from .history import record
from .importer import Template, register
from .notify import notify, users_with
from .school_calendar import school_year_bounds
from .util import EVENT_TYPE_LABEL, fmt_date, plural_he

COLUMNS = ["סוג", "שם או מקצוע", "קבוצה", "תאריך", "שעה"]  # חובה
OPTIONAL_COLUMNS = ["מורה", "ימים חסומים לפני", "משך משוער"]  # משך בשעות, כמו בטופס האירוע (R1 #201)
TYPE_FROM_TEXT = {v: k for k, v in EVENT_TYPE_LABEL.items()} | {k: k for k in EVENT_TYPE_LABEL}
INSTITUTION_NAMES = {"כל המוסד", "כל הסמינר"}
DEFAULT_TIME = time(9, 0)  # שעה ריקה בגיליון (החלטה 557)
DATE_FORMATS = ("%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%d/%m/%y", "%d.%m.%y")  # ייצוא של Google Sheets בעברית
INACTIVE = (EventStatus.cancelled, EventStatus.rejected, EventStatus.expired)

GROUP_UNKNOWN = "הקבוצה לא זוהתה"
NO_COORDINATOR = "לא נמצאה מרכזת למקצוע או להתמחות"
MANY_COORDINATORS = "נמצאו כמה מרכזות להתמחות. יש לבחור מרכזת"
ALREADY_ON_BOARD = "האירוע כבר קיים בלוח"


# ---------------- פענוח תאים ----------------

def parse_date(value: Any) -> date | None:
    s = str(value or "").strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        pass
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_time(value: Any) -> time | None:
    s = str(value or "").strip()
    if not s:
        return DEFAULT_TIME
    try:
        parts = s.split(":")
        return time(int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)
    except (ValueError, IndexError):
        return None


def parse_int(value: Any, default: int = 0) -> int | None:
    s = str(value or "").strip()
    if not s:
        return default
    try:
        return int(float(s))
    except ValueError:
        return None


def parse_hours(value: Any) -> int | None:
    """משך בשעות (מספר חיובי, למשל 1.5), בדקות. ריק = None. ValueError אם הערך לא תקין."""
    s = str(value if value is not None else "").strip()
    if not s:
        return None
    hours = float(s)
    if not 0 < hours * 60 < 2 ** 31:  # גם nan ו-inf; הגבול העליון הוא של העמודה במסד
        raise ValueError(s)
    minutes = round(hours * 60)
    if minutes < 1:
        raise ValueError(s)
    return minutes


def find_group(db: Session, name: str) -> tuple[GroupType, int | None] | None:
    """קבוצה לפי שם מדויק: התמחות, כיתת אם, או "כל המוסד"."""
    if name in INSTITUTION_NAMES:
        return GroupType.institution, None
    sp = db.query(Specialization).filter(Specialization.name == name).first()
    if sp is not None:
        return GroupType.specialization, sp.id
    hc = db.query(HomeClass).filter(HomeClass.name == name).first()
    if hc is not None:
        return GroupType.home_class, hc.id
    return None


def find_owner(db: Session, subject: Subject | None, gt: GroupType, gid: int | None) -> tuple[User | None, str]:
    """המרכזת של השורה (עסקי §5.1.7.2): מרכזת המקצוע; אחרת מרכזת ההתמחות (אם יש אחת בדיוק);
    כיתת אם וכל המוסד – אחראית הקודש הראשונה (החלטה 556)."""
    if subject is not None and subject.coordinator_id:
        return db.get(User, subject.coordinator_id), ""
    coords = users_with(db, Role.coordinator.value)
    if gt == GroupType.specialization:
        mine = [u for u in coords if any(s.id == gid for s in u.specializations)]
        if len(mine) == 1:
            return mine[0], ""
        return None, (MANY_COORDINATORS if mine else NO_COORDINATOR)
    kodesh = [u for u in coords if u.has_perm("kodesh")]
    return (kodesh[0], "") if kodesh else (None, NO_COORDINATOR)


def _message(e: HTTPException) -> str:
    d = e.detail
    if isinstance(d, dict):
        return str(d.get("message_he") or d)
    return str(d)


# ---------------- התבנית ----------------

@register
class BoardTemplate(Template):
    kind = "board"
    title = "לוח המבחנים (Google Sheets)"
    columns = COLUMNS
    extensions = (".xlsx", ".csv")

    def key(self, row):
        d = parse_date(row.get("תאריך"))
        return ((row.get("שם או מקצוע") or "").strip(), (row.get("קבוצה") or "").strip(),
                d.isoformat() if d else row.get("תאריך"))

    # שלב 1: פענוח השורה, בלי בעלות
    def _parse(self, db: Session, row: dict) -> tuple[str, Any]:
        t = TYPE_FROM_TEXT.get((row.get("סוג") or "").strip())
        if t is None:
            return "error", "סוג אירוע לא מוכר"
        d = parse_date(row.get("תאריך"))
        if d is None:
            return "error", "תאריך לא תקין"
        start, end = school_year_bounds(today())
        if not start <= d <= end:
            return "error", "התאריך מחוץ לשנת הלימודים הנוכחית"
        tm = parse_time(row.get("שעה"))
        if tm is None:
            return "error", "שעה לא תקינה"
        bb = parse_int(row.get("ימים חסומים לפני"))
        if bb is None:
            return "error", "ימים חסומים לפני צריך להיות מספר"
        try:
            duration = parse_hours(row.get("משך משוער"))
        except ValueError:
            return "error", "משך משוער צריך להיות מספר שעות חיובי (למשל 1.5)"
        title = (row.get("שם או מקצוע") or "").strip()
        gname = (row.get("קבוצה") or "").strip()
        grp = find_group(db, gname)
        if grp is None:
            return "unknown", GROUP_UNKNOWN
        subj = db.query(Subject).filter(Subject.name == title).first() if title else None
        etype = EventType(t)
        return "ok", {
            "type": etype.value, "title": title, "subject_id": subj.id if subj else None,
            "group_type": grp[0].value, "group_id": grp[1], "group": gname, "date": d.isoformat(),
            "time": tm.strftime("%H:%M"), "teacher": (row.get("מורה") or "").strip() or None,
            "fixed": etype == EventType.external_exam,  # ברירת מחדל: גמיש, חוץ ממבחן חיצוני (עסקי §5.1.7.6)
            "blocked_before": bb, "duration_minutes": duration, "source": EventSource.import_.value,
        }

    # שלב 2: בשם מרכזת – אותה בדיקה כמו טופס האירוע (E1), ואירוע שכבר בלוח
    def _finish(self, db: Session, data: dict, owner: User) -> tuple[str, Any]:
        from ..routers.events import EventIn, _validate_scope  # אותה בדיקה בדיוק כמו ביצירה ידנית (החלטה 559)
        try:
            body = EventIn(type=data["type"], title=data["title"], subject_id=data["subject_id"],
                           group_type=data["group_type"], group_id=data["group_id"], date=data["date"],
                           time=data["time"], teacher_name=data["teacher"], fixed=data["fixed"],
                           blocked_before=data["blocked_before"], blocked_after=0,
                           duration_minutes=data["duration_minutes"])
            fields = svc.normalize_fields(body.model_dump())
            _validate_scope(db, owner, body)
        except HTTPException as e:
            msg = _message(e)
            return "error", (f"{owner.full_name}: {msg}" if e.status_code == 403 else msg)
        except ValidationError:
            return "error", "השורה לא תקינה"
        day_err = svc.school_day_error(db, body.type, body.date)
        if day_err:
            return "error", day_err
        if _on_board(db, body.title, body.group_type, body.group_id, body.date):
            return "duplicate", ALREADY_ON_BOARD
        return "ok", {**data, "fixed": fields["fixed"], "blocked_before": fields["blocked_before"],
                      "owner_id": owner.id, "owner": owner.full_name}

    def classify(self, db, row, ctx):
        status, data = self._parse(db, row)
        if status != "ok":
            return status, data
        owner, why = find_owner(db, db.get(Subject, data["subject_id"]) if data["subject_id"] else None,
                                GroupType(data["group_type"]), data["group_id"])
        if owner is None:
            return "unknown", why
        return self._finish(db, data, owner)

    def save(self, db, items, ctx, user):
        """שורה שנוספה ללוח אחרי התצוגה המקדימה (למשל מקובץ אחר של אותו לוח) לא נוצרת שוב: היא מסומנת
        ככפולה ונספרת בכפולות של הייבוא (החלטה 991). הנעילה לפי מפתח האירוע – כדי שגם שתי שמירות במקביל
        לא יעברו שתיהן את הבדיקה."""
        _lock_keys(db, [_key_of(it) for it in items])
        created, skipped = [], []
        for it in items:
            if _on_board(db, *_key_of(it)):
                skipped.append(it)
            else:
                created.append(self._create(db, it, user, ctx))
        if skipped:
            _mark_duplicates(db, ctx.get("import_id"), skipped)
        record_clashes(db, created, ctx.get("import_id"), user)
        return len(created)

    def resolve(self, db, row, target_id, ctx, user):
        """המזכירה משייכת שורה שלא זוהתה למרכזת (החלטה 560). אותה בדיקה כמו בייבוא, בשם המרכזת שנבחרה."""
        status, data = self._parse(db, row.raw)
        if status == "unknown":
            bad(f"{data}. יש לתקן את הקבוצה בגיליון ולייבא שוב, או לדחות את השורה")
        if status != "ok":
            bad(f"השורה לא תקינה: {data}")
        owner = db.get(User, target_id) if target_id else None
        if owner is None or not owner.has(Role.coordinator) or not owner.active:  # FIX57 (#325), כמו בטופס
            bad("יש לבחור מרכזת")
        assert owner is not None
        _lock_keys(db, [_key_of(data)])  # הבדיקה "כבר בלוח" ב-_finish – אחרי הנעילה (החלטה 991)
        status, data = self._finish(db, data, owner)
        if status != "ok":
            bad(f"אי אפשר לשייך את השורה: {data}")
        e = self._create(db, data, user, ctx)
        record_clashes(db, [e], ctx.get("import_id"), user)
        return data

    def commit_report(self, db, job):
        return report_items(db, job.id)

    def _create(self, db: Session, it: dict, user: User, ctx: dict) -> Event:
        owner = db.get(User, it["owner_id"])
        assert owner is not None
        e = Event(type=EventType(it["type"]), title=it["title"], subject_id=it.get("subject_id"),
                  group_type=GroupType(it["group_type"]), group_id=it["group_id"],
                  date=date.fromisoformat(it["date"]), time=time.fromisoformat(it["time"]),
                  teacher_name=it.get("teacher"), fixed=bool(it["fixed"]), blocked_before=it.get("blocked_before", 0),
                  blocked_after=0, duration_minutes=it.get("duration_minutes"), postponable=False, status=EventStatus.draft, owner_id=owner.id,
                  typed_by_id=user.id, source=EventSource.import_)
        db.add(e)
        db.flush()
        build_participants(db, e)
        db.flush()
        record(db, "event", e.id, "ייבוא מהלוח", actor=owner, typed_by=user,
               new={**svc.creation_snapshot(e), "import_id": ctx.get("import_id")})
        svc.publish(db, e, owner, notify_students=False)  # בלי התראות לתלמידות (עסקי §5.1.7.5)
        return e


# ---------------- כבר בלוח (FIX25) ----------------

BoardKey = tuple[str, GroupType, int | None, date]


def _key_of(it: dict) -> BoardKey:
    return it["title"], GroupType(it["group_type"]), it["group_id"], date.fromisoformat(it["date"])


def _on_board(db: Session, title: str, group_type: GroupType, group_id: int | None, d: date) -> bool:
    """אירוע פעיל עם אותו שם, קבוצה ותאריך כבר בלוח."""
    q = db.query(Event.id).filter(Event.title == title, Event.group_type == group_type,
                                  Event.date == d, Event.status.notin_(INACTIVE))
    q = q.filter(Event.group_id.is_(None) if group_id is None else Event.group_id == group_id)
    return q.first() is not None


def _lock_keys(db: Session, keys: list[BoardKey]) -> None:
    """נעילת טרנזקציה לכל מפתח, בסדר קבוע (כדי ששתי שמירות לא ינעלו זו את זו הפוך)."""
    names = sorted({f"board:{t}|{g.value}|{gid}|{d.isoformat()}" for t, g, gid, d in keys})
    for n in names:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:n))"), {"n": n})


def _mark_duplicates(db: Session, import_id: int | None, items: list[dict]) -> None:
    """שורות שהתבררו בשמירה ככפולות: הסטטוס של השורה והספירה של הייבוא מתעדכנים, כמו בתצוגה המקדימה."""
    from .importer import DUPLICATE, VALID
    ids = [it["_row_id"] for it in items if it.get("_row_id")]
    for row in db.query(ImportRow).filter(ImportRow.id.in_(ids)):
        row.status, row.error = DUPLICATE, ALREADY_ON_BOARD
    job = db.get(ImportJob, import_id) if import_id else None
    if job is not None and job.counts is not None:
        job.counts = {**job.counts, VALID: job.counts.get(VALID, 0) - len(ids),
                      DUPLICATE: job.counts.get(DUPLICATE, 0) + len(ids)}
    db.flush()


# ---------------- 081: התנגשויות אחרי הייבוא ----------------

def record_clashes(db: Session, events: list[Event], import_id: int | None, uploader: User) -> list[Clash]:
    """בדיקת התנגשויות (מנוע E2) על האירועים המיובאים. לא חוסמת: כל זוג נרשם פעם אחת כ"לא מטופל"."""
    db.flush()
    seen: set[frozenset[int]] = set()
    if import_id is not None:  # זוגות שכבר נרשמו באותו ייבוא (שיוך ידני מהתור אחרי השמירה)
        for c in db.query(Clash).filter(Clash.import_id == import_id):
            seen.add(frozenset((c.event_id, c.existing_event_id or 0)))
    new: list[Clash] = []
    for e in events:
        if e.type not in EXAM_TYPES:
            continue
        for f in svc.check_event(db, e):
            if f.kind != engine.CLASH:
                continue
            pair = frozenset((e.id, f.event_id))
            if pair in seen:
                continue
            seen.add(pair)
            c = Clash(event_id=e.id, existing_event_id=f.event_id, kind=engine.CLASH, subkind=f.subkind,
                      student_ids=list(f.student_ids), source="import", import_id=import_id)
            db.add(c)
            new.append(c)
    db.flush()
    if new:
        _notify_clashes(db, new, import_id, uploader)
    return new


def _involving(db: Session, import_id: int | None, uid: int) -> int:
    q = db.query(Clash).join(Event, Event.id == Clash.event_id).filter(Clash.import_id == import_id)
    return sum(1 for c in q if uid in (c.event.owner_id, c.existing_event.owner_id if c.existing_event else None))


def _notify_clashes(db: Session, new: list[Clash], import_id: int | None, uploader: User) -> None:
    """כל מרכזת: הודעה אחת בסיכום היומי על ההתנגשויות שלה (שורה לכל התנגשות, group_key לייבוא).
    המזכירה שייבאה: הודעה עם קישור לדוח."""
    by_coord: dict[int, list[Clash]] = {}
    for c in new:
        other = c.existing_event
        for uid in {c.event.owner_id, other.owner_id if other else None} - {None}:
            by_coord.setdefault(uid, []).append(c)  # type: ignore[arg-type]
    for uid, cs in by_coord.items():
        n = _involving(db, import_id, uid)
        title = "התנגשות בלוח המיובא" if n == 1 else f"{n} התנגשויות בלוח המיובא"
        to = db.get(User, uid)
        for c in cs:
            other = c.existing_event
            notify(db, to, "import_clash", title,
                   body=f"{c.event.title} מול {other.title if other else ''}, {fmt_date(c.event.date)}, "
                        f"{plural_he(len(c.student_ids or []), 'תלמידה אחת', 'תלמידות')}",
                   link="/import-clashes", channels=("digest",), group_key=f"import-clashes-{import_id}",
                   ref_type="import", ref_id=import_id)
    total = db.query(Clash).filter(Clash.import_id == import_id).count() if import_id else len(new)
    notify(db, uploader, "import_clash_report", f"דוח התנגשויות אחרי ייבוא הלוח: {plural_he(total, 'התנגשות אחת', 'התנגשויות')}",
           body="ההתנגשויות לא חסמו את הייבוא. המרכזות קיבלו הודעה",
           link=f"/import-clashes?import_id={import_id}" if import_id else "/import-clashes",
           group_key=f"import-clash-report-{import_id}", ref_type="import", ref_id=import_id)


def clash_out(db: Session, c: Clash) -> dict:
    e, o = c.event, c.existing_event
    return {
        "id": c.id, "import_id": c.import_id, "source": c.source, "resolved": c.resolved,
        "created_at": c.created_at.isoformat(), "subkind": c.subkind,
        "subkind_label": engine.SUBKIND_LABEL.get(c.subkind, c.subkind), "students": len(c.student_ids or []),
        "event_id": e.id, "event": e.title, "event_date": e.date.isoformat(),
        "group": group_name(db, e.group_type, e.group_id), "owner_id": e.owner_id, "owner": e.owner.full_name,
        "other_id": o.id if o else None, "other": o.title if o else None,
        "other_date": o.date.isoformat() if o else None,
        "other_group": group_name(db, o.group_type, o.group_id) if o else None,
        "other_owner_id": o.owner_id if o else None, "other_owner": o.owner.full_name if o else None,
    }


def report_items(db: Session, import_id: int) -> list[dict]:
    """דוח ההתנגשויות של ייבוא אחד (למזכירות)."""
    return [clash_out(db, c) for c in
            db.query(Clash).filter(Clash.import_id == import_id).order_by(Clash.id).all()]


# ---------------- הדגל יורד כשהאירוע הוזז או בוטל (F12, החלטה 562) ----------------

def _resolve_clashes_of(db: Session, event_id: int) -> None:
    for c in db.query(Clash).filter(Clash.resolved.is_(False),
                                    or_(Clash.event_id == event_id, Clash.existing_event_id == event_id)):
        c.resolved = True


@bus.subscribe(bus.EventDateChanged)
def on_event_moved(db: Session, ev: bus.EventDateChanged) -> None:
    _resolve_clashes_of(db, ev.event.id)


@bus.subscribe(bus.EventCancelled)
def on_event_cancelled(db: Session, ev: bus.EventCancelled) -> None:
    _resolve_clashes_of(db, ev.event.id)
