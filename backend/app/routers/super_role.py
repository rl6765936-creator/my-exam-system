"""תפקיד-על (R1 #201): כל הבקשות שממתינות למרכזות, ואישור או דחייה במקום מרכזת בבקשה דחופה או כשלא ענתה בזמן."""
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
    """can_decide=false: הבקשה רגילה, והמרכזת עוד בתוך זמן התגובה, או שבעלת התפקיד שלחה אותה."""
    return svc.pending(db, user)


class DecideIn(BaseModel):
    type: Literal["approval", "postpone", "eligibility", "makeup_change"]
    id: int
    approve: bool
    reason: str | None = None


class DecideOut(BaseModel):
    ok: bool = True
    # cancelled: ביקשת לאשר, אבל הבדיקה החוזרת מצאה שהמצב השתנה, והבקשה בוטלה במקום לאשר (החלטה 1001)
    status: Literal["approved", "rejected", "cancelled"]
    reason: str | None = None


@router.post("/requests/decide", response_model=DecideOut)
def decide(body: DecideIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    """200 גם כשהבקשה בוטלה בבדיקה החוזרת: הביטול נשמר (לא 409, שהיה מבטל את השמירה), והסטטוס אומר שלא אושרה."""
    out = svc.decide(db, body.type, body.id, user, body.approve, body.reason)
    db.commit()
    return DecideOut(**out)
