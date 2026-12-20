"""השלמות ובוגרות – צד המרכזות והמזכירות (משימות 022–050)."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    Debt, DebtStatus, Event,
    MakeupRequest, MakeupSlot, MRStatus, Role, Student,
    Subject, User, Note,
)
from ..security import (
    STAFF, bad, forbid, in_coordinator_scope, require_roles, scope_filter,
)
from ..services import makeup as mk
from ..services import makeup_placement as placement
from ..services.notify import notify
from ..services.util import (
    DEBT_REASON_LABEL, DEBT_STATUS_LABEL, MR_STATUS_LABEL, fmt_time,
)

router = APIRouter()
SEC = require_roles(Role.secretary)
COORD = require_roles(Role.coordinator)


def mr_out(mr: MakeupRequest) -> dict:
    return {"id": mr.id, "attempt": mr.attempt_no, "status": mr.status.value, "status_label": MR_STATUS_LABEL[mr.status.value],
            "slot": {"id": mr.slot.id, "date": mr.slot.date.isoformat(), "time": fmt_time(mr.slot.time)} if mr.slot else None,
            "opened_by": mr.opened_by.full_name if mr.opened_by else None, "created_at": mr.created_at.isoformat(),
            "eligibility_note": mr.eligibility_note, "result_note": mr.no_show_reason,
            "call_pref": mr.call_pref.value}


def debt_out(d: Debt, with_requests=True) -> dict:
    out = {"id": d.id, "student_id": d.student_id, "student": d.student.full_name, "national_id": d.student.national_id,
           "home_class": d.student.home_class.name if d.student.home_class else None,
           "student_status": d.student.status.value,
           "event_id": d.event_id, "event": d.event.title, "event_date": d.event.date.isoformat(),
           "subject": d.subject.name if d.subject else None, "reason": d.reason.value,
           "reason_label": DEBT_REASON_LABEL[d.reason.value], "status": d.status.value,
           "status_label": DEBT_STATUS_LABEL[d.status.value], "teacher": d.teacher_name,
           "close_reason": d.close_reason, "created_at": d.created_at.isoformat()}
    if with_requests:
        out["requests"] = [mr_out(r) for r in d.requests]
        a = mk.active_request(d)
        out["active_request"] = mr_out(a) if a else None
    return out


# ---------------- חובות ----------------

@router.get("/debts")
def list_debts(status: str = "open", subject_id: int | None = None, home_class_id: int | None = None,
               user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    q = scope_filter(db, user, db.query(Debt).join(Debt.event), subject_col=Debt.subject_id, owner_col=Event.owner_id)
    if status == "open":
        q = q.filter(Debt.status.in_([DebtStatus.open, DebtStatus.in_progress]))
    if subject_id:
        q = q.filter(Debt.subject_id == subject_id)
    rows = q.order_by(Debt.created_at.desc()).all()
    if home_class_id:
        rows = [d for d in rows if d.student.home_class_id == home_class_id]
    return [debt_out(d) for d in rows]


class ReasonIn(BaseModel):
    reason: str


class CloseIn(BaseModel):
    """סגירה ידנית (025): סוג הנימוק, ופירוט (חובה ב"אחר", לא חובה בפטור ובעבודה חלופית). החלטה 304."""
    kind: Literal["exemption", "alternative_work", "other"] = "other"
    reason: str | None = None


@router.post("/duties/{did}/close")
@router.post("/debts/{did}/close", deprecated=True)  # הנתיב הישן מאב הטיפוס, נשאר לתאימות (החלטה 305)
def close_debt(did: int, body: CloseIn, user: User = Depends(COORD), db: Session = Depends(get_db)):
    """רק מרכזת המקצוע (או מי שמחליפה אותה) סוגרת חובה פתוחה, עם נימוק חובה (§10.2, עסקי §7.1.2)."""
    d = db.get(Debt, did)
    if d is None:
        raise HTTPException(404, "לא נמצא")
    if not in_coordinator_scope(db, user, d.subject_id, d.event.owner_id):
        forbid("רק מרכזת המקצוע יכולה לסגור חובה")
    mk.close_manually(db, d, user, body.reason, body.kind)
    db.commit()
    return debt_out(d)


@router.get("/students/{sid}/debts")
def student_debts(sid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    return [debt_out(d) for d in db.query(Debt).filter(Debt.student_id == sid).order_by(Debt.created_at.desc()).all()]


# פתיחת בקשה בשם תלמידה ואישור זכאות: routers/makeup_requests.py (POST /makeup-requests,
# GET/POST /makeup-requests/eligibility; M3).


# ---------------- חריגות (034) ----------------
# אין יותר בקשת חריגה למבחן שלישי ביום: יום מלא פשוט לא ניתן לבחירה (M4, החלטה 313).

# ---------------- מועדי השלמה ----------------
# יצירה, צפייה, שינוי, ביטול, הערות וטופס מבחן: routers/makeup_sessions.py (/makeup-sessions, M2 #147).
# תוצאות, ערכת PDF, רשימת נבחנות ותבנית ייבוא של מועד (M5 #158): שם, תחת /makeup-sessions/{id}/results ו-/kit.


# ---------------- שיבוצים (033, 035) ----------------
# אין אישור שיבוץ של המזכירות (M4, החלטה 311). החלפת יום וביטול עוברים למרכזת: routers/makeup_requests.py.

# ---------------- בוגרות (044–047) ----------------
# עברו ל-routers/graduates.py (G1, #164), באותם נתיבים.


@router.get("/debts/{did}/slots")
def debt_slots(did: int, user: User = Depends(require_roles(Role.secretary)), db: Session = Depends(get_db)):
    d = db.get(Debt, did)
    if d is None:
        raise HTTPException(404, "לא נמצא")
    return placement.slot_options(db, d)


# ---------------- הערות תפקיד-על על תלמידה ----------------

class NoteIn(BaseModel):
    text: str


@router.post("/students/{sid}/notes")
def student_note(sid: int, body: NoteIn, user: User = Depends(require_roles(Role.super_role)), db: Session = Depends(get_db)):
    """מגיעה למרכזות של המקצועות שבהם יש לה חובות, בסיכום היומי."""
    s = db.get(Student, sid)
    db.add(Note(author_id=user.id, target_type="student", target_id=sid, text=body.text))
    subj_ids = {d.subject_id for d in db.query(Debt).filter(Debt.student_id == sid).all() if d.subject_id}
    coords = {x.coordinator_id for x in db.query(Subject).filter(Subject.id.in_(subj_ids)).all() if x.coordinator_id}
    for cid in coords:
        notify(db, db.get(User, cid), "management_note", f"הערת תפקיד-על על {s.full_name}", body=body.text,
               channels=("digest",))
    db.commit()
    return {"sent_to": len(coords)}


@router.get("/students/{sid}/notes")
def student_notes(sid: int, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    return [{"author": n.author.full_name, "text": n.text, "at": n.created_at.isoformat()}
            for n in db.query(Note).filter_by(target_type="student", target_id=sid).all()]
