"""ניהול כיתות אם (U11, #452): רשימה, הוספה, עריכה ומחיקה.

מורשות: מזכירות (מי שמנהלת תלמידות ושיוכים היום) ובעלת תפקיד-על (ניהול המערכת). הכללים ב-services/home_classes.py.
"""
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import HomeClass, Role, User
from ..security import bad, require_roles
from ..services import home_classes as svc
from ..services.input_rules import GraduationYear

router = APIRouter()

MANAGERS = require_roles(Role.secretary, Role.super_role)


class HomeClassIn(BaseModel):
    name: str
    graduation_year: GraduationYear = None


class HomeClassOut(BaseModel):
    id: int
    name: str
    graduation_year: int | None
    student_count: int  # תלמידות משויכות (בכל מצב)
    event_count: int  # אירועים לכיתה (בכל סטטוס)
    delete_block: str | None  # למה אי אפשר למחוק, או null כשאפשר


def _out(h: HomeClass, students: int, events: int) -> HomeClassOut:
    return HomeClassOut(id=h.id, name=h.name, graduation_year=h.graduation_year, student_count=students,
                        event_count=events, delete_block=svc.block_reason(h.name, students, events))


def _commit(db: Session, change: Callable[[], HomeClass]) -> HomeClass:
    """שתי שמירות במקביל של אותו שם ושנה: האילוץ במסד עוצר את השנייה, והיא מקבלת 400 ולא 500."""
    try:
        h = change()
        db.commit()
        return h
    except IntegrityError:
        db.rollback()
        bad("כבר יש כיתה באותו שם ובאותה שנת סיום")


def _get(db: Session, hid: int) -> HomeClass:
    h = db.get(HomeClass, hid)
    if h is None:
        raise HTTPException(404, "הכיתה לא נמצאה")
    return h


@router.get("/home-classes", response_model=list[HomeClassOut])
def list_home_classes(user: User = Depends(MANAGERS), db: Session = Depends(get_db)):
    rows = db.query(HomeClass).order_by(HomeClass.graduation_year.asc().nulls_last(), HomeClass.name).all()
    use = svc.usage(db)
    return [_out(h, *use.get(h.id, (0, 0))) for h in rows]


@router.post("/home-classes", response_model=HomeClassOut)
def create_home_class(body: HomeClassIn, user: User = Depends(MANAGERS), db: Session = Depends(get_db)):
    h = _commit(db, lambda: svc.create(db, body.name, body.graduation_year, user))
    return _out(h, 0, 0)


@router.put("/home-classes/{hid}", response_model=HomeClassOut)
def update_home_class(hid: int, body: HomeClassIn, user: User = Depends(MANAGERS), db: Session = Depends(get_db)):
    h = _get(db, hid)
    _commit(db, lambda: svc.edit(db, h, body.name, body.graduation_year, user))
    return _out(h, *svc.usage(db, [h.id])[h.id])


@router.delete("/home-classes/{hid}")
def delete_home_class(hid: int, user: User = Depends(MANAGERS), db: Session = Depends(get_db)):
    svc.delete(db, _get(db, hid), user)
    db.commit()
    return {"ok": True}
