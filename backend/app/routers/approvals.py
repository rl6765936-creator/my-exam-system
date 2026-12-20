"""בקשות אישור על התנגשות (Issue #154, E4; טכנולוגי §10.2 – approvals).

GET /approvals/pending – ממתינות לקול שלי · GET /approvals/mine – ששלחתי · GET /approvals/{id} – דף הבקשה
(עם הטלפון של כל מאשרת) · POST /approvals/{id}/vote – אישור או דחייה עם נימוק · POST /approvals/{id}/cancel.
POST /approvals/{id}/decide ו-/cancel הישנים ב-routers/events.py עוברים דרך אותו שירות.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ApprovalRequest, Role, User
from ..security import STAFF, WORKERS, forbid, require_roles
from ..services import approvals as svc

router = APIRouter()


def _get(db: Session, rid: int) -> ApprovalRequest:
    req = db.get(ApprovalRequest, rid)
    if req is None:
        raise HTTPException(404, "הבקשה לא נמצאה")
    return req


@router.get("/approvals/pending")
def pending(user: User = Depends(require_roles(Role.coordinator, Role.secretary, Role.super_role)), db: Session = Depends(get_db)):
    """בקשות שממתינות לאישור שלי (כולל כמחליפה), לפי יעד התשובה. מזכירה: בקשות שהמרכזת לא ענתה עליהן בזמן."""
    return [svc.request_out(db, r, user) for r in svc.pending_for(db, user)]


@router.get("/approvals/mine")
def mine(user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """בקשות ששלחתי (מזכירה: ששלחה בשם מרכזת), מהחדשה לישנה."""
    return [svc.request_out(db, r, user) for r in svc.sent_by(db, user)]


@router.get("/approvals/{rid}")
def detail(rid: int, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    req = _get(db, rid)
    if not svc.can_view_request(db, user, req):
        forbid()
    return svc.request_out(db, req, user)


class VoteIn(BaseModel):
    decision: str  # approved / rejected
    note: str | None = None


@router.post("/approvals/{rid}/vote")
def vote(rid: int, body: VoteIn, user: User = Depends(require_roles(Role.coordinator, Role.secretary, Role.super_role)),
         db: Session = Depends(get_db)):
    """מרכזת (או מחליפה): אישור או דחייה עם נימוק. מזכירה: רק אישור, ורק כשהמרכזת לא ענתה בזמן (החלטה 505).
    תפקיד-על: אישור או דחייה, רק בבקשה דחופה או כשהמרכזת לא ענתה בזמן, עם סיבה חובה בשדה note (#201)."""
    req = _get(db, rid)
    svc.vote(db, req, user, body.decision, body.note)
    db.commit()
    return {"status": req.status.value, "request": svc.request_out(db, req, user)}
