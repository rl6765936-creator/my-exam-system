"""תשלום על השלמה במזכירות (החלטה 1690). services/makeup_payment.py.

- GET  /makeup-payments/unpaid        – "אושרו וטרם שולמו": רשימת המזכירה (מזכירה ומזכירת-על)
- POST /makeup-payments/{id}/paid     – "שולם": ההשלמה נרשמת
- POST /makeup-payments/{id}/undo     – ביטול "שולם" שנעשה בטעות, באותו יום
- GET  /makeup-payments/status        – מרכזת (ותפקיד-על): מצב התשלום של בקשות בתחום שלה, לקריאה בלבד
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import MakeupRequest, Role, User
from ..security import has_role, in_coordinator_scope, manage_scope, require_roles
from ..services import makeup_payment as pay

router = APIRouter()
SECRETARY = require_roles(Role.secretary)  # מזכירת-על נחשבת מזכירה
COORD_OR_SUPER = require_roles(Role.coordinator, Role.super_role)


def _mr(db: Session, rid: int) -> MakeupRequest:
    mr = db.get(MakeupRequest, rid)
    if mr is None:
        raise HTTPException(404, "בקשה לא נמצאה")
    return mr


@router.get("/makeup-payments/unpaid")
def unpaid(user: User = Depends(SECRETARY), db: Session = Depends(get_db)):
    return {"rows": [pay.row(m) for m in pay.unpaid_rows(db) if m.slot is not None],
            "payment_required": pay.required(db)}


@router.post("/makeup-payments/{rid}/paid")
def mark_paid(rid: int, user: User = Depends(SECRETARY), db: Session = Depends(get_db)):
    mr = pay.mark_paid(db, _mr(db, rid), user)
    db.commit()
    return pay.row(mr)


@router.post("/makeup-payments/{rid}/undo")
def undo_paid(rid: int, user: User = Depends(SECRETARY), db: Session = Depends(get_db)):
    mr = pay.undo_paid(db, _mr(db, rid), user)
    db.commit()
    return pay.row(mr)


@router.get("/makeup-payments/status")
def status(user: User = Depends(COORD_OR_SUPER), db: Session = Depends(get_db)):
    """מרכזת: רק המקצועות שלה (ושל מי שהיא מחליפה). תפקיד-על: כל המוסד."""
    if has_role(user, Role.coordinator):
        scope = manage_scope(db, user)
        return {"rows": pay.status_rows(
            db, lambda m: in_coordinator_scope(db, user, m.debt.subject_id, m.debt.event.owner_id, scope))}
    return {"rows": pay.status_rows(db, lambda m: True)}
