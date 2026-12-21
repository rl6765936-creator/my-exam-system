"""בדיקת התנגשויות בטופס האירוע (Issue #150, E3): תצוגת הממצאים, מועדים חלופיים ולוח עומס צבוע.

אפיון: עסקי §5.1.1, §5.1.2, §8.1 · טכנולוגי §5.2, §5.3, §10.2 · UML §7.1, §12 (BR-20).

המנוע עצמו (מה מתנגש) ב-`services/clash.py`. כאן מה שהטופס צריך מעליו:

    ids = form_participants(db, group_type, group_id, exclude, add)  # רשימת המשתתפות כפי שהיא בטופס
    r = report(db, owner, proposed, clash.check(db, proposed))      # מה מוצג למרכזת
    load_map(db, start, end, ids, event_type=..., ...)              # הלוח הצבוע
    find_day(db, start, end, ids, event_type=..., ...)              # "מצאי לי יום" (U4, #409)

`report` מחזיר את "תצוגת ההתנגשות" – החוזה של POST /conflicts/check ושל תשובת POST /events כשלא נשמר:

    status               "free" / "load" / "clash"
    findings             [{kind, subkind, subkind_label, event_id, title, date, type, group, count,
                           my_student_names, approver_id, approver_name, own_event, needs_approval_from_me, ...}]
    has_clash            יש ממצא שדורש אישור
    load_only            יש רק עומס (אזהרה)
    needs_approval_from  שמות המרכזות האחרות שצריכות לאשר (בלי בעלת האירוע עצמה)
    approver_ids         המזהים שלהן – בשביל בקשת האישור (#154, E4)
    alternatives         [{date, load, level}] – רק כשיש התנגשות
    no_alternative       יש התנגשות ואין תאריך פנוי בטווח
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, timedelta
from datetime import time as Time

from sqlalchemy import distinct, select
from sqlalchemy.orm import Session

from ..models import EXAM_TYPES, Event, EventParticipant, EventType, GroupType, Student, User
from ..security import allowed_groups
from . import clash as engine
from .clash import Finding, ProposedEvent
from .groups import group_students
from .school_calendar import SchoolDays

FREE, LOAD, CLASH = "free", engine.LOAD, engine.CLASH


def form_participants(db: Session, group_type: GroupType, group_id: int | None, exclude: Iterable[int] = (),
                      add: Iterable[int] = ()) -> set[int]:
    """המשתתפות כפי שהן בטופס, בלי לשמור: תלמידות הקבוצה, פחות מי שהוצאה, ועוד מי שנוספה
    (אותו כלל כמו groups.build_participants – הוספה גוברת על הוצאה)."""
    ids = {s.id for s in group_students(db, GroupType(group_type), group_id)}
    return (ids - set(exclude)) | set(add)


def owner_students(db: Session, owner: User) -> set[int]:
    """התלמידות "של" המרכזת (BR-20): תלמידות הקבוצות שבאחריותה. בלי "כל המוסד"."""
    ids: set[int] = set()
    for gt, gid in allowed_groups(db, owner):
        if gt == GroupType.institution.value:
            continue
        ids |= {s.id for s in group_students(db, GroupType(gt), gid)}
    return ids


def findings_view(db: Session, owner: User, findings: list[Finding], mine: set[int]) -> list[dict]:
    """פרטי הממצאים לתצוגה (עסקי §8.1): אילו אירועים, תאריכים, קבוצות, כמה תלמידות, שמות רק של התלמידות
    של בעלת האירוע המוצע, סוג, ומי צריכה לאשר. מזהי התלמידות לא יוצאים מהשרת."""
    names_needed = set().union(*(set(f.student_ids) & mine for f in findings)) if findings else set()
    names = {s.id: s.full_name for s in db.query(Student).filter(Student.id.in_(names_needed))} if names_needed else {}
    out = []
    for f in findings:
        d = f.as_dict()
        d.pop("student_ids", None)
        d["count"] = len(f.student_ids)
        d["subkind_label"] = engine.SUBKIND_LABEL.get(f.subkind, f.subkind)
        d["my_student_names"] = sorted(names[i] for i in f.student_ids if i in names)
        d["approver_name"] = f.owner_name if f.kind == CLASH else None
        d["own_event"] = f.kind == CLASH and f.approver_id == owner.id
        d["needs_approval_from_me"] = d["own_event"]
        out.append(d)
    return out


def approver_ids(findings: Iterable[Finding], owner: User) -> set[int]:
    """מי צריכה לאשר: בעלות האירועים שמתנגשים, חוץ מבעלת האירוע המוצע (היא מאשרת במקום – #154)."""
    return {f.approver_id for f in findings if f.kind == CLASH and f.approver_id and f.approver_id != owner.id}


def alternatives(db: Session, p: ProposedEvent, allowed: Callable[[date], bool] | None = None) -> list[dict]:
    """מועדים חלופיים לאירוע מוצע (טכנולוגי §5.3), בלי האירוע עצמו כשהוא קיים."""
    return engine.alternatives(db, target=p.date, student_ids=set(p.student_ids), event_type=p.type,
                               blocked_before=p.blocked_before, blocked_after=p.blocked_after,
                               exclude_event_ids={p.event_id} if p.event_id else None, allowed=allowed,
                               time=p.time, duration_minutes=p.duration_minutes)


def report(db: Session, owner: User, p: ProposedEvent, findings: list[Finding], *,
           allowed: Callable[[date], bool] | None = None) -> dict:
    """תצוגת ההתנגשות (ראו את החוזה בראש הקובץ). owner – בעלת האירוע המוצע (גם כשמזכירה מקלידה)."""
    has = engine.has_clash(findings)
    alts = alternatives(db, p, allowed) if has else []
    others = approver_ids(findings, owner)
    return {
        "status": CLASH if has else (LOAD if findings else FREE),
        "findings": findings_view(db, owner, findings, owner_students(db, owner)),
        "has_clash": has,
        "load_only": bool(findings) and not has,
        "needs_approval_from": sorted({f.owner_name or "" for f in findings if f.approver_id in others}),
        "approver_ids": sorted(others),
        "alternatives": alts,
        "no_alternative": has and not alts,
    }


def load_map(db: Session, start: date, end: date, student_ids: set[int], *, event_type: EventType | None = None,
             blocked_before: int = 0, blocked_after: int = 0,
             exclude_event_ids: set[int] | None = None, time: Time | None = None,
             duration_minutes: int | None = None) -> list[dict]:
    """הלוח הצבוע (עסקי §5.1.1 סעיף 3, טכנולוגי §5.2): לכל יום בטווח – יום לימודים?, שם החג / "שבת",
    ציון העומס של המשתתפות ורמתו (0–3), מספר האירועים שלהן, ומה יקרה אם האירוע ייקבע בו
    (expected: "clash" / "load" / None; רק כשנמסר סוג וביום לימודים)."""
    sd = SchoolDays(db)
    exclude = set(exclude_event_ids or ())
    scores = engine.load_by_day(db, start, end, student_ids, exclude)
    counts = engine.events_by_day(db, start, end, student_ids, exclude)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    school = [d for d in days if sd.is_school_day(d)]
    expected = engine.expected_by_day(db, school, student_ids=student_ids, event_type=event_type,
                                      blocked_before=blocked_before, blocked_after=blocked_after,
                                      exclude_event_ids=exclude, sd=sd, time=time,
                                      duration_minutes=duration_minutes) if event_type else {}
    out = []
    for d in days:
        off = sd.off.get(d)
        out.append({"date": d.isoformat(), "school_day": sd.is_school_day(d),
                    "holiday": off.name if off else ("שבת" if d.weekday() == 5 else None),
                    "score": scores.get(d, 0), "level": engine.load_level(scores.get(d, 0), len(student_ids)),
                    "events": counts.get(d, 0), "expected": expected.get(d)})
    return out


# ---------------- חיפוש יום מתאים (U4, Issue #409) ----------------
#
# "מצאי לי יום" בטופס יצירת המבחן, בלי בינה מלאכותית (החלטות 1542–1546). אין כאן לוגיקת התנגשויות חדשה:
# החיפוש הוא clash.alternatives עם allowed(d) (הטווח וימי השבוע שסומנו) ועם חלון שמכסה את הטווח, ולכן אותם
# כללים בדיוק כמו במועדים החלופיים: בלי התנגשות, בלי ימים חסומים, רק ימי לימודים, ובלי "מקרה חריג" (שישי).
#
#     start, end = find_day_range("next_week", today())
#     find_day(db, start, end, ids, event_type=..., skip_weekdays={4}, time=..., duration_minutes=...)

PERIODS = ("this_week", "next_week", "two_weeks", "month", "custom")
MAX_PERIOD_DAYS = 92  # טווח מתאריך עד תאריך: עד שלושה חודשים, כדי שהסריקה תישאר קצרה
NEXT_PERIOD_TRIES = 6  # "אין יום פנוי": כמה טווחים באותו אורך בודקים אחרי הטווח שנבחר
SATURDAY = 5  # date.weekday()


def find_day_range(period: str, today_: date, start: date | None = None, end: date | None = None) -> tuple[date, date]:
    """הטווח לחיפוש (החלטה 1542). שבוע = ראשון עד שבת. החיפוש מתחיל לכל המוקדם מחר, כמו במועדים החלופיים."""
    tomorrow = today_ + timedelta(days=1)
    if period == "this_week":
        return tomorrow, today_ + timedelta(days=(SATURDAY - today_.weekday()) % 7)
    if period == "next_week":
        sunday = today_ + timedelta(days=(6 - today_.weekday()) % 7 or 7)
        return sunday, sunday + timedelta(days=6)
    if period == "two_weeks":
        return tomorrow, today_ + timedelta(days=14)
    if period == "month":
        return tomorrow, today_ + timedelta(days=30)
    if start is None or end is None:
        raise ValueError("בטווח מתאריך עד תאריך צריך לבחור את שני התאריכים")
    if start > end:
        raise ValueError("תאריך הסיום לפני תאריך ההתחלה")
    if (end - start).days >= MAX_PERIOD_DAYS:
        raise ValueError(f"אפשר לחפש בטווח של עד {MAX_PERIOD_DAYS} ימים")
    return max(start, tomorrow), end


def _exams_by_week(db: Session, first: date, last: date, student_ids: set[int],
                   exclude_event_ids: set[int]) -> dict[date, int]:
    """כמה מבחנים פעילים יש למשתתפות בכל שבוע (המפתח: יום ראשון של השבוע). להסבר בכרטיס בלבד."""
    if not student_ids:
        return {}
    stmt = (select(distinct(Event.id), Event.date)
            .join(EventParticipant, EventParticipant.event_id == Event.id)
            .where(Event.status.in_(engine.ACTIVE), Event.type.in_(EXAM_TYPES), Event.date.between(first, last),
                   engine._among(EventParticipant.student_id, student_ids),
                   EventParticipant.manually_excluded.is_(False), EventParticipant.pending_add.is_(False)))
    if exclude_event_ids:
        stmt = stmt.where(Event.id.not_in(exclude_event_ids))
    out: dict[date, int] = {}
    for _eid, d in db.execute(stmt):
        week = _week_start(d)
        out[week] = out.get(week, 0) + 1
    return out


def _week_start(d: date) -> date:
    """יום ראשון של השבוע של d."""
    return d - timedelta(days=(d.weekday() + 1) % 7)


def find_days(db: Session, start: date, end: date, student_ids: set[int], *, event_type: EventType,
              blocked_before: int = 0, blocked_after: int = 0, exclude_event_ids: set[int] | None = None,
              skip_weekdays: Iterable[int] = (), time: Time | None = None,
              duration_minutes: int | None = None) -> list[dict]:
    """עד alternatives.count ימים פנויים ב-[start, end], ממוינים לפי עומס ואז לפי הקרבה לתחילת הטווח.

    clash.alternatives סביב היום שלפני הטווח, עם חלון שמכסה את כל ימי הלימודים בטווח, ו-allowed שמשאיר רק
    ימים בטווח שלא סומנו (skip_weekdays – date.weekday()). כך המרחק מ-target הוא המרחק מתחילת הטווח.
    לכל יום: date, load, level, events (אירועי המשתתפות באותו יום), week_exams (מבחנים שלהן באותו שבוע)
    ו-reasons – קודים להסבר שהלקוח מציג (closest, no_load, low_load, no_exam_this_week). בלי טקסט חופשי.
    """
    if start > end:
        return []
    skip = set(skip_weekdays)
    exclude = set(exclude_event_ids or ())
    sd = SchoolDays(db)
    window = sd.between(start, end + timedelta(days=1)) + 1  # תמיד לפחות 1 (0 היה מחליף לברירת המחדל)

    def allowed(d: date) -> bool:
        return start <= d <= end and d.weekday() not in skip

    alts = engine.alternatives(db, target=start - timedelta(days=1), student_ids=student_ids,
                               event_type=event_type, blocked_before=blocked_before, blocked_after=blocked_after,
                               exclude_event_ids=exclude, allowed=allowed, window=window, time=time,
                               duration_minutes=duration_minutes)
    if not alts:
        return []
    found = [date.fromisoformat(a["date"]) for a in alts]
    counts = engine.events_by_day(db, min(found), max(found), student_ids, exclude)
    weeks = _exams_by_week(db, _week_start(min(found)), _week_start(max(found)) + timedelta(days=6), student_ids,
                           exclude)
    earliest = min(found)
    out = []
    for a, d in zip(alts, found):
        week_exams = weeks.get(_week_start(d), 0)
        reasons = []
        if d == earliest:
            reasons.append("closest")
        if a["level"] == 0:
            reasons.append("no_load")
        elif a["level"] == 1:
            reasons.append("low_load")
        if week_exams == 0:
            reasons.append("no_exam_this_week")
        out.append({**a, "events": counts.get(d, 0), "week_exams": week_exams, "reasons": reasons})
    return out


def find_day(db: Session, start: date, end: date, student_ids: set[int], **kw) -> dict:
    """תוצאת "מצאי לי יום": הימים, ואם אין – הטווח הבא שיש בו יום פנוי (next_period), או None.

    הטווח הבא מתחיל אחרי הטווח שנבחר ובאותו אורך (לפחות שבוע), ונבדקים עד NEXT_PERIOD_TRIES טווחים כאלה."""
    days = find_days(db, start, end, student_ids, **kw)
    out: dict = {"start": start.isoformat(), "end": end.isoformat(), "students": len(student_ids), "days": days,
                 "no_day": not days, "next_period": None}
    if days:
        return out
    length = max((end - start).days + 1, 7)  # לפחות שבוע, גם כש"השבוע" כבר כמעט נגמר
    s = max(start, end + timedelta(days=1))
    for _ in range(NEXT_PERIOD_TRIES):
        e = s + timedelta(days=length - 1)
        more = find_days(db, s, e, student_ids, **kw)
        if more:
            out["next_period"] = {"start": s.isoformat(), "end": e.isoformat(), "date": more[0]["date"]}
            break
        s = e + timedelta(days=1)
    return out
