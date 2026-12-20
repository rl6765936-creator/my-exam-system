"""תפקיד-על (R1 #201): כל הבקשות שממתינות למרכזות, ואישור במקום מרכזת בבקשה דחופה או כשלא ענתה בזמן."""
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Role, User
from ..security import require_roles
from ..services import super_role as svc

router = APIRouter(prefix="/super")
SUPER = require_roles(Role.super_role)


@router.get("/requests")
def requests(user: User = Depends(SUPER), db: Session = Depends(get_db)):
    """can_approve=false: הבקשה רגילה, והמרכזת עוד בתוך זמן התגובה."""
    return svc.pending(db, user)


class ApproveIn(BaseModel):
    type: Literal["approval", "postpone", "eligibility", "makeup_change"]
    id: int
    reason: str | None = None


@router.post("/requests/approve")
def approve(body: ApproveIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    svc.approve(db, body.type, body.id, user, body.reason)
    db.commit()
    return {"ok": True}
