"""בוגרות – מסך המזכירות (G1, #164; משימות 044–047). הלוגיקה: services/graduates.py.

הנתיבים נשארו כמו באב הטיפוס (עברו לכאן מ-routers/makeup.py). כולם למזכירות בלבד (מזכירת-על נחשבת מזכירה).
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    GradReminder, GradReminderRecipient, MakeupRequest, MakeupSlot, MRStatus, Role, Student, StudentStatus, User,
)
from ..security import bad, require_roles
from ..serializers import student_out
from ..services import graduates as gr
from ..services import makeup_placement as placement
from ..services.util import GRAD_STATUS_LABEL

router = APIRouter()
SEC = require_roles(Role.secretary)


def _student(db: Session, sid: int) -> Student:
    s = db.get(Student, sid)
    if s is None:
        raise HTTPException(404, "לא נמצא")
    return s


def graduate_out(db: Session, s: Student) -> dict:
    d = student_out(s)
    d["grad_status_label"] = GRAD_STATUS_LABEL[s.grad_status.value] if s.grad_status else ""
    d["remaining"] = gr.remaining_debts(db, s.id)
    d["active_requests"] = gr.active_placements(db, s.id)
    d["grad_since"] = s.grad_since.isoformat() if s.grad_since else None
    d["grad_cert_date"] = s.grad_cert_date.isoformat() if s.grad_cert_date else None
    return d


# ---------------- 044: רשימה, מעבר מרוכז ופרטי קשר ----------------

@router.get("/graduates")
def graduates(user: User = Depends(SEC), db: Session = Depends(get_db)):
    rows = (db.query(Student).filter(Student.status == StudentStatus.graduate)
            .order_by(Student.last_name, Student.first_name).all())
    return [graduate_out(db, s) for s in rows]


@router.get("/graduates/suggested")
def grads_suggested(user: User = Depends(SEC), db: Session = Depends(get_db)):
    return [{**student_out(s), "remaining": gr.remaining_debts(db, s.id),
             "active_requests": gr.active_placements(db, s.id)} for s in gr.suggested_graduates(db)]


class TransitionIn(BaseModel):
    ids: list[int]


@router.post("/graduates/transition")
def grads_transition(body: TransitionIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """מעבר מרוכז. הכול או כלום (400 עם שמות התלמידות שלא מתאימות)."""
    n = gr.make_graduates(db, body.ids, user)
    db.commit()
    return {"count": n}


class ContactIn(BaseModel):
    phone: str | None = None
    email: str | None = None


@router.patch("/graduates/{sid}")
def grad_contact(sid: int, body: ContactIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """עריכת טלפון ומייל של בוגרת (עסקי §7.1.9 #2)."""
    s = _student(db, sid)
    gr.update_contact(db, s, body.phone, body.email, user)
    db.commit()
    return graduate_out(db, s)


# ---------------- 045: שיבוץ בוגרת בפעולה אחת ----------------
# ⚠️ לבדוק שוב אחרי מיזוג PR #200 (M5): נקודת הקצה הועברה כמו שהיא מ-routers/makeup.py, בלי שינוי.
# החלק [045] (רישום מקצה לקצה, והודעות תוצאה לבוגרת בכל הערוצים) עוד לא נבנה ולא נבדק – הוא תלוי ב-#158.

class RegisterIn(BaseModel):
    request_id: int
    slot_id: int


@router.post("/graduates/{sid}/assign")
def grad_assign(sid: int, body: RegisterIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """בוגרת: המזכירות בוחרת יום ומשבצת בפעולה אחת (045). רק בקשה שכבר אושרה (לבחור מועד)."""
    mr = db.get(MakeupRequest, body.request_id)
    if mr is None or mr.debt.student_id != sid:
        bad("בקשה לא נמצאה")
    if mr.status != MRStatus.awaiting_session_choice:
        bad("אפשר לשבץ רק בקשה שאושרה וממתינה ליום")
    res = placement.pick(db, mr, db.get(MakeupSlot, body.slot_id), user)
    db.commit()
    return {"ok": True, **res}


# ---------------- 047: תעודה ----------------

@router.post("/graduates/{sid}/certificate")
def grad_cert(sid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    s = _student(db, sid)
    gr.mark_certificate(db, s, user)
    db.commit()
    return graduate_out(db, s)


# ---------------- 046: תזכורת חצי-שנתית ----------------

def reminder_out(db: Session, r: GradReminder) -> dict:
    return {"id": r.id, "date": r.date.isoformat(), "status": r.status,
            "recipients": [{"id": x.id, "student_id": x.student_id, "student": x.student.full_name,
                            "removed": x.removed, "remaining": gr.remaining_debts(db, x.student_id)}
                           for x in sorted(r.recipients, key=lambda x: (x.student.last_name, x.student.first_name))]}


@router.get("/graduates/reminders")
def grad_reminders(user: User = Depends(SEC), db: Session = Depends(get_db)):
    return [reminder_out(db, r) for r in db.query(GradReminder).order_by(GradReminder.date.desc()).limit(6).all()]


@router.post("/graduates/reminders/recipients/{rid}/toggle")
def grad_reminder_toggle(rid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """הורדת בוגרת מהרשימה (או החזרה), רק לפני השליחה."""
    x = db.get(GradReminderRecipient, rid)
    if x is None:
        raise HTTPException(404, "לא נמצא")
    removed = gr.toggle_recipient(db, x, user)
    db.commit()
    return {"removed": removed}


@router.post("/graduates/reminders/{rid}/send-now")
def grad_reminder_send(rid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """שליחה מיידית (כלי הדמו ומקרה חריג). בדרך כלל המשימה graduates.semiannual שולחת בתאריך."""
    r = db.get(GradReminder, rid)
    if r is None:
        raise HTTPException(404, "לא נמצא")
    n = gr.send_grad_reminder(db, r, user)
    db.commit()
    return {"sent": n}
