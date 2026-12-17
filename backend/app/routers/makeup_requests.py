"""בקשות השלמה וזכאות (משימה M3, #148). נקודות הקצה לפי טכנולוגי §10.2:

- GET  /me/duties                    – כרטיסי החובות הפתוחות של התלמידה (028)
- POST /makeup-requests              – פתיחת בקשה לחובה אחת או כמה: התלמידה, או המזכירות בשמה (029, 030)
- GET  /makeup-requests/eligibility  – הבקשות שממתינות לזכאות בתחום של המרכזת (031)
- POST /makeup-requests/eligibility  – אישור מרוכז, או דחייה אחת עם נימוק (031)
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Debt, MakeupRequest, Role, Student, User
from ..security import acting_ids, bad, forbid, has_role, in_coordinator_scope, my_subject_ids, require_roles
from ..services import makeup_requests as svc
from ..services.school_calendar import SchoolDays
from ..services.util import CALL_PREF_LABEL, MR_STATUS_LABEL

router = APIRouter()
STUDENT = require_roles(Role.student)
OPENERS = require_roles(Role.student, Role.secretary)  # מזכירת-על נחשבת מזכירה
COORD = require_roles(Role.coordinator)


def _cards(db: Session, user: User) -> dict:
    return {"cards": [svc.duty_card(db, d) for d in svc.open_duties(db, user.student_id)],
            "call_options": [{"value": k, "label": v} for k, v in CALL_PREF_LABEL.items()]}


@router.get("/me/duties")
def my_duties(user: User = Depends(STUDENT), db: Session = Depends(get_db)):
    """רק חובות שעוד צריך להשלים, בלי חובות סגורות ובלי היסטוריית ניסיונות (עסקי §7.2.1)."""
    return _cards(db, user)


@router.get("/me/makeups", deprecated=True)
def my_makeups_legacy(user: User = Depends(STUDENT), db: Session = Depends(get_db)):
    """השם של אב הטיפוס. נשאר זמנית לענפים מקבילים; קוד חדש משתמש ב-/me/duties (החלטה 261)."""
    return _cards(db, user)


class OpenIn(BaseModel):
    duty_ids: list[int]
    student_id: int | None = None  # מזכירה: בשם איזו תלמידה. תלמידה: לא נדרש


def request_out(mr: MakeupRequest) -> dict:
    return {"id": mr.id, "duty_id": mr.debt_id, "attempt": mr.attempt_no, "status": mr.status.value,
            "status_label": MR_STATUS_LABEL[mr.status.value], "batch_id": mr.batch_id,
            "opened_by": mr.opened_by.full_name if mr.opened_by else None, "created_at": mr.created_at.isoformat()}


@router.post("/makeup-requests")
def open_requests(body: OpenIn, user: User = Depends(OPENERS), db: Session = Depends(get_db)):
    """בקשה נפרדת לכל חובה שסומנה, עם batch_id משותף. הכול או כלום."""
    if has_role(user, Role.student):
        if body.student_id not in (None, user.student_id):
            forbid()
        student_id = user.student_id
    else:
        if body.student_id is None:
            bad("יש לבחור תלמידה")
        if db.get(Student, body.student_id) is None:
            raise HTTPException(404, "התלמידה לא נמצאה")
        student_id = body.student_id
    if not body.duty_ids:
        bad("יש לסמן חובות")
    duties = db.query(Debt).filter(Debt.id.in_(body.duty_ids)).all()
    if len(duties) != len(set(body.duty_ids)):
        raise HTTPException(404, "חובה לא נמצאה")
    if any(d.student_id != student_id for d in duties):
        if has_role(user, Role.student):
            forbid()
        bad("החובה אינה של התלמידה שנבחרה")
    mrs = svc.open_requests(db, duties, user)
    db.commit()
    return {"batch_id": mrs[0].batch_id, "requests": [request_out(m) for m in mrs]}


@router.get("/makeup-requests/eligibility")
def eligibility_queue(user: User = Depends(COORD), db: Session = Depends(get_db)):
    """בקשות שממתינות לזכאות במקצועות של המרכזת (ושל מי שהיא מחליפה), עם הניסיונות הקודמים."""
    sd = SchoolDays(db)
    return [svc.queue_row(db, mr, sd) for mr in
            svc.eligibility_queue(db, my_subject_ids(db, user), acting_ids(db, user))]


class EligibilityIn(BaseModel):
    ids: list[int]
    approve: bool
    note: str | None = None


@router.post("/makeup-requests/eligibility")
def eligibility_decide(body: EligibilityIn, user: User = Depends(COORD), db: Session = Depends(get_db)):
    """אישור מרוכז, או דחייה של בקשה אחת עם נימוק חובה. רק מרכזת המקצוע (או המחליפה שלה)."""
    ids = list(dict.fromkeys(body.ids))
    if not ids:
        bad("יש לסמן בקשות")
    mrs = db.query(MakeupRequest).filter(MakeupRequest.id.in_(ids)).all()
    if len(mrs) != len(ids):
        raise HTTPException(404, "בקשה לא נמצאה")
    for mr in mrs:
        if not in_coordinator_scope(db, user, mr.debt.subject_id, mr.debt.event.owner_id):
            forbid("הבקשה אינה במקצוע שלך")
    svc.decide_eligibility(db, mrs, user, body.approve, body.note)
    db.commit()
    return {"ok": True, "count": len(mrs)}
