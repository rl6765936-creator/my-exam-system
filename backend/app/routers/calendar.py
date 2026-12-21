"""לוח המוסד וימי לימודים (משימה 014). רק מזכירות עורכות; כל המשתמשות (גם תלמידות) קוראות.

הלוגיקה ב-`services/school_calendar.py`. כאן רק בדיקת הרשאה, קלט ו-commit.
"""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import DayType, InstitutionDay, Role, User
from ..security import STAFF, bad, require_roles
from ..services import calendar_import  # noqa: F401 – רושם את תבנית הייבוא "calendar" (U15)
from ..services import school_calendar as cal

router = APIRouter()
EDIT = require_roles(Role.secretary)  # מזכירה ומזכירת-על
READ = require_roles(*STAFF, Role.student)
MAX_SCHOOL_DAYS_RANGE = 400


@router.get("/calendar")
def calendar_list(start: date | None = None, end: date | None = None,
                  user: User = Depends(READ), db: Session = Depends(get_db)):
    """החגים והחופשות בלוח, יום לכל שורה (תקופה = כמה שורות רצופות עם אותו שם וסוג)."""
    q = db.query(InstitutionDay)
    if start:
        q = q.filter(InstitutionDay.date >= start)
    if end:
        q = q.filter(InstitutionDay.date <= end)
    return [{"id": d.id, "date": d.date.isoformat(), "type": d.type.value, "name": d.name}
            for d in q.order_by(InstitutionDay.date).all()]


class PeriodIn(BaseModel):
    start: date
    end: date | None = None  # בלי סיום = יום אחד
    type: DayType
    name: str


class PeriodEditIn(PeriodIn):
    old_start: date
    old_end: date


@router.post("/calendar")
def calendar_add(body: PeriodIn, user: User = Depends(EDIT), db: Session = Depends(get_db)):
    """הוספת חג או חופשה בטווח תאריכים. יום שכבר בלוח מקבל את השם והסוג החדשים."""
    days = cal.set_period(db, body.start, body.end or body.start, body.type, body.name, actor=user)
    db.commit()
    return {"ok": True, "days": len(days)}


@router.put("/calendar/period")
def calendar_edit(body: PeriodEditIn, user: User = Depends(EDIT), db: Session = Depends(get_db)):
    """עריכת תקופה: [old_start, old_end] יוצאת מהלוח ו-[start, end] נכנסת, בשינוי אחד."""
    cal.replace_period(db, body.old_start, body.old_end, body.start, body.end or body.start,
                       body.type, body.name, actor=user)
    db.commit()
    return {"ok": True}


@router.delete("/calendar/period")
def calendar_remove_period(start: date, end: date, user: User = Depends(EDIT), db: Session = Depends(get_db)):
    days = cal.remove_period(db, start, end, actor=user)
    db.commit()
    return {"ok": True, "days": len(days)}


@router.delete("/calendar/{did}")
def calendar_delete(did: int, user: User = Depends(EDIT), db: Session = Depends(get_db)):
    d = db.get(InstitutionDay, did)
    if d is None:
        raise HTTPException(404, "לא נמצא")
    cal.remove_day(db, d, actor=user)
    db.commit()
    return {"ok": True}


@router.get("/school-days")
def school_days(from_: date = Query(alias="from"), to: date = Query(),
                user: User = Depends(READ), db: Session = Depends(get_db)):
    """ימי הלימודים בטווח [from, to] עם המספר הסידורי (ordinal) שלהם (אפיון טכנולוגי §5.1)."""
    if to < from_:
        bad("טווח תאריכים לא תקין")
    if (to - from_).days > MAX_SCHOOL_DAYS_RANGE:
        bad(f"אפשר לבקש עד {MAX_SCHOOL_DAYS_RANGE} ימים")
    sd = cal.SchoolDays(db)
    out = []
    cur = from_
    while cur <= to:
        if sd.is_school_day(cur):
            out.append({"date": cur.isoformat(), "ordinal": sd.ordinal(cur)})
        cur += timedelta(days=1)
    return out
