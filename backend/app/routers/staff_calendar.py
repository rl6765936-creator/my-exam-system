"""הלוח המרכזי לצוות: `GET /api/calendar/central` (E5 #151, טכנולוגי §10.2). החלטות 340–349.

הלוגיקה ב-`services/staff_calendar.py`. כאן רק הרשאה, קלט ומודל התשובה (כדי ששדה שלא הוגדר – הערות פנימיות,
קבצים, שמות תלמידות – לא ייצא גם בטעות, ושהטיפוסים ייכנסו ל-`gen:api`).
"""
from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import EventType, User
from ..security import STAFF, require_roles
from ..services import staff_calendar as svc

router = APIRouter()


class OwnerOut(BaseModel):
    id: int
    name: str


class CentralEventOut(BaseModel):
    id: int
    type: str
    type_label: str
    title: str
    subject: str | None
    date: str
    time: str
    duration_minutes: int | None
    group_type: str
    group_id: int | None
    group: str
    color: str | None
    status: str
    status_label: str
    students_count: int
    partial_class: bool  # U3: מבחן לחלק מהכיתה (החלטה 614)
    owner: OwnerOut
    moved: bool
    fixed: bool
    blocked_before: int
    blocked_after: int
    can_move: bool = False  # U7 (#446): אפשר לגרור ליום אחר (פורסם, בתחום שלה, בלי בקשה פתוחה)


class CentralSessionOut(BaseModel):
    id: int
    date: str
    time: str
    status: str
    subjects: list[str]
    students: int


class HolidayOut(BaseModel):
    date: str
    name: str
    type: str


class LoadDayOut(BaseModel):
    score: int  # ניקוד העומס (החלטה 5)
    level: int  # 0 פנוי, 1 קל, 2 בינוני, 3 כבד (ספים בהגדרות, החלטה 401)


class CentralOut(BaseModel):
    events: list[CentralEventOut]
    makeup_sessions: list[CentralSessionOut]
    holidays: list[HolidayOut]
    load: dict[str, LoadDayOut] | None


@router.get("/calendar/central", response_model=CentralOut)
def central_calendar(start: date, end: date, group_type: str | None = None, group_id: int | None = None,
                     type: EventType | None = None, owner_id: int | None = None, scope: str = "all",
                     with_load: bool = False,
                     user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    """הלוח המרכזי: אירועים, מועדי השלמה, חגים, ועומס לכל יום אם `with_load=true`.

    `scope` (למרכזת): `all` כל מה שנוגע אליה (STAFF-v6-all: לא כל המוסד) · `mine` המבחנים בתחום שלה · `my_students` אירועים של התלמידות שלה ·
    `my_spec` ההתמחויות שלה. מזכירות ותפקיד-על רואות תמיד את כל המוסד.
    """
    f = svc.Filters(group_type=group_type, group_id=group_id, type=type.value if type else None,
                    owner_id=owner_id, scope=scope)
    return svc.central(db, user, start, end, f, with_load=with_load)
