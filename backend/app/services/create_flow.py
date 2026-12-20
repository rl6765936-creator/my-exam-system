"""בדיקת התנגשויות בטופס האירוע (Issue #150, E3): תצוגת הממצאים, מועדים חלופיים ולוח עומס צבוע.

אפיון: עסקי §5.1.1, §5.1.2, §8.1 · טכנולוגי §5.2, §5.3, §10.2 · UML §7.1, §12 (BR-20).

המנוע עצמו (מה מתנגש) ב-`services/clash.py`. כאן מה שהטופס צריך מעליו:

    ids = form_participants(db, group_type, group_id, exclude, add)  # רשימת המשתתפות כפי שהיא בטופס
    r = report(db, owner, proposed, clash.check(db, proposed))      # מה מוצג למרכזת
    load_map(db, start, end, ids, event_type=..., ...)              # הלוח הצבוע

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

from sqlalchemy.orm import Session

from ..models import EventType, GroupType, Student, User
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
