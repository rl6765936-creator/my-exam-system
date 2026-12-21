"""כיתות אם: הוספה, עריכה ומחיקה (U11, #452, החלטות 1620–1623).

- כיתה מזוהה בשם ובשנת סיום. אסור שתי כיתות באותו שם ובאותה שנת סיום (גם כששתיהן בלי שנה),
  ומותר אותו שם בשנות סיום שונות. הבדיקה כאן נותנת הודעה ברורה, והאילוץ במסד שומר גם על מקביליות.
- מחיקה רק לכיתה ריקה: בלי תלמידות משויכות (בכל מצב, גם בוגרות) ובלי אירועים לכיתה (בכל סטטוס, גם שבוטלו),
  כדי שלא יישארו תלמידות בלי כיתה ואירועים בלי קבוצה.
- כל שינוי נרשם בהיסטוריה (סוג "home_class"), באותה טרנזקציה. אין כאן commit.
"""
from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import Event, GroupType, HomeClass, Student, User
from ..security import bad
from .history import record
from .util import plural_he

NAME_MAX = 100


def _clean_name(name: str | None) -> str:
    name = " ".join((name or "").split())  # רווחים כפולים ורווח בקצוות לא יוצרים כיתה "אחרת"
    if not name:
        bad("יש למלא שם כיתה")
    if len(name) > NAME_MAX:
        bad(f"שם הכיתה ארוך מדי (עד {NAME_MAX} תווים)")
    return name


def _check_unique(db: Session, name: str, year: int | None, except_id: int | None = None) -> None:
    q = db.query(HomeClass).filter(HomeClass.name == name)
    q = q.filter(HomeClass.graduation_year.is_(None) if year is None else HomeClass.graduation_year == year)
    if except_id is not None:
        q = q.filter(HomeClass.id != except_id)
    if q.first() is not None:
        bad(f"כבר יש כיתה בשם {name} עם שנת סיום {year}" if year is not None
            else f"כבר יש כיתה בשם {name} בלי שנת סיום")


def _snapshot(h: HomeClass) -> dict:
    return {"name": h.name, "graduation_year": h.graduation_year}


def usage(db: Session, ids: list[int] | None = None) -> dict[int, tuple[int, int]]:
    """לכל כיתה: (מספר התלמידות המשויכות, מספר האירועים לכיתה). שתי שאילתות לכל הרשימה."""
    sq = db.query(Student.home_class_id, func.count()).filter(Student.home_class_id.isnot(None))
    eq = db.query(Event.group_id, func.count()).filter(Event.group_type == GroupType.home_class,
                                                       Event.group_id.isnot(None))
    if ids is not None:
        sq = sq.filter(Student.home_class_id.in_(ids))
        eq = eq.filter(Event.group_id.in_(ids))
    students: dict[int, int] = {int(k): n for k, n in sq.group_by(Student.home_class_id).all()}
    events: dict[int, int] = {int(k): n for k, n in eq.group_by(Event.group_id).all()}
    keys = set(students) | set(events) | set(ids or [])
    return {k: (students.get(k, 0), events.get(k, 0)) for k in keys}


def block_reason(name: str, students: int, events: int) -> str | None:
    """למה אי אפשר למחוק (או None). ההודעה אומרת כמה תלמידות משויכות, כדי שיהיה ברור מה להעביר קודם."""
    if not students and not events:
        return None
    parts = []
    if students:
        parts.append("משויכת אליה תלמידה אחת" if students == 1 else f"משויכות אליה {students} תלמידות")
    if events:
        parts.append(f"יש לה {plural_he(events, 'אירוע אחד', 'אירועים')}")
    return (f"אי אפשר למחוק את הכיתה {name}: {' ו'.join(parts)}. "
            "אפשר למחוק רק כיתה ריקה. קודם מעבירים את התלמידות לכיתה אחרת.")


def create(db: Session, name: str, year: int | None, actor: User) -> HomeClass:
    name = _clean_name(name)
    _check_unique(db, name, year)
    h = HomeClass(name=name, graduation_year=year)
    db.add(h)
    db.flush()
    record(db, "home_class", h.id, "הוספת כיתה", actor=actor, new=_snapshot(h))
    return h


def edit(db: Session, h: HomeClass, name: str, year: int | None, actor: User) -> HomeClass:
    name = _clean_name(name)
    old = _snapshot(h)
    new = {"name": name, "graduation_year": year}
    if old == new:
        return h
    _check_unique(db, name, year, except_id=h.id)
    h.name, h.graduation_year = name, year
    db.flush()
    changed = [k for k in old if old[k] != new[k]]
    record(db, "home_class", h.id, "עריכת כיתה", actor=actor,
           old={k: old[k] for k in changed}, new={k: new[k] for k in changed})
    return h


def delete(db: Session, h: HomeClass, actor: User) -> None:
    students, events = usage(db, [h.id])[h.id]
    reason = block_reason(h.name, students, events)
    if reason:
        bad(reason)
    record(db, "home_class", h.id, "מחיקת כיתה", actor=actor, old=_snapshot(h))
    db.delete(h)
    db.flush()
