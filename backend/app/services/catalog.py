"""מקצועות והתמחויות: עריכה והורדה מהבחירה (FIX71 #359, תשובת המרכזות לשאלה 7, החלטה 1431).

- בעלת תפקיד-על מתקנת מקצוע (שם, התמחות, סימון "קודש") והתמחות (שם, צבע).
- הורדה מהבחירה (`active=False`): המקצוע או ההתמחות לא מופיעים יותר בטפסים ובבחירות, ואי אפשר לבחור אותם למבחן
  חדש (`routers.events._check_selectable`), אבל הם נשארים במבחנים, בחובות ובהיסטוריה הישנים (נשארים ב-/basedata עם
  הסימון `active`, כדי שהשמות במבחנים הישנים יוצגו). אפשר להחזיר לבחירה.
- אי אפשר להוריד מהבחירה כשיש מבחנים עתידיים (מהיום והלאה, לא בוטלו) או חובות השלמה פתוחות.
- כל שינוי נרשם בהיסטוריה.
"""
from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..clock import today
from ..models import EXAM_TYPES, Debt, DebtStatus, Event, EventStatus, GroupType, Specialization, Subject, User
from ..security import bad
from .history import record
from .util import plural_he

OPEN_DEBT = (DebtStatus.open, DebtStatus.in_progress)


def _future_exams(db: Session, *conds) -> int:
    return (db.query(Event).filter(or_(*conds), Event.type.in_(list(EXAM_TYPES)), Event.date >= today(),
                                   Event.status != EventStatus.cancelled).count())


def _block_reason(future: int, debts: int, what: str) -> str | None:
    if not future and not debts:
        return None
    parts = []
    if future:
        parts.append(plural_he(future, "מבחן עתידי אחד", "מבחנים עתידיים"))
    if debts:
        parts.append(plural_he(debts, "חוב השלמה פתוח אחד", "חובות השלמה פתוחים"))
    return f"אי אפשר להוריד את {what} מהבחירה: יש {' ו-'.join(parts)}. אפשר להוריד אחרי שיסתיימו."


def subject_block_reason(db: Session, s: Subject) -> str | None:
    future = _future_exams(db, Event.subject_id == s.id)
    debts = db.query(Debt).filter(Debt.subject_id == s.id, Debt.status.in_(OPEN_DEBT)).count()
    return _block_reason(future, debts, f"המקצוע {s.name}")


def spec_block_reason(db: Session, s: Specialization) -> str | None:
    subject_ids = [i for (i,) in db.query(Subject.id).filter(Subject.specialization_id == s.id).all()]
    conds = [(Event.group_type == GroupType.specialization) & (Event.group_id == s.id)]
    if subject_ids:
        conds.append(Event.subject_id.in_(subject_ids))
    future = _future_exams(db, *conds)
    debt_conds = [Debt.specialization_id == s.id] + ([Debt.subject_id.in_(subject_ids)] if subject_ids else [])
    debts = db.query(Debt).filter(or_(*debt_conds), Debt.status.in_(OPEN_DEBT)).count()
    return _block_reason(future, debts, f"ההתמחות {s.name}")


def _clean_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        bad("שם הוא שדה חובה")
    return name


def edit_subject(db: Session, s: Subject, name: str, specialization_id: int | None, is_kodesh: bool,
                 actor: User) -> None:
    name = _clean_name(name)
    if db.query(Subject).filter(Subject.name == name, Subject.id != s.id).first():
        bad(f"מקצוע בשם {name} כבר קיים")
    if specialization_id is not None and db.get(Specialization, specialization_id) is None:
        bad("התמחות לא קיימת")
    old = {"name": s.name, "specialization_id": s.specialization_id, "is_kodesh": bool(s.is_kodesh)}
    new = {"name": name, "specialization_id": specialization_id, "is_kodesh": bool(is_kodesh)}
    if old == new:
        return
    s.name, s.specialization_id, s.is_kodesh = name, specialization_id, bool(is_kodesh)
    record(db, "subject", s.id, "עריכת מקצוע", actor=actor, old=old, new=new)


def edit_spec(db: Session, s: Specialization, name: str, color: str | None, actor: User) -> None:
    name = _clean_name(name)
    if db.query(Specialization).filter(Specialization.name == name, Specialization.id != s.id).first():
        bad(f"התמחות בשם {name} כבר קיימת")
    old, new = {"name": s.name, "color": s.color}, {"name": name, "color": color}
    if old == new:
        return
    s.name, s.color = name, color
    record(db, "specialization", s.id, "עריכת התמחות", actor=actor, old=old, new=new)


def set_subject_active(db: Session, s: Subject, active: bool, actor: User) -> None:
    if bool(s.active) == active:
        return
    if not active:
        why = subject_block_reason(db, s)
        if why:
            bad(why)
    s.active = active
    record(db, "subject", s.id, "החזרת מקצוע לבחירה" if active else "הורדת מקצוע מהבחירה", actor=actor,
           old={"active": not active}, new={"active": active})


def set_spec_active(db: Session, s: Specialization, active: bool, actor: User) -> None:
    if bool(s.active) == active:
        return
    if not active:
        why = spec_block_reason(db, s)
        if why:
            bad(why)
    s.active = active
    record(db, "specialization", s.id, "החזרת התמחות לבחירה" if active else "הורדת התמחות מהבחירה", actor=actor,
           old={"active": not active}, new={"active": active})
