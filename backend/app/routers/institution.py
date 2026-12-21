"""פרטי המוסד שמוצגים גם לפני התחברות (U16, #457, החלטה 1670).

`GET /api/institution` – שם הסמינר למסך הכניסה ולמסכי איפוס הסיסמה. בלי התחברות, ובכוונה רק השם:
טלפון המזכירות ושאר ההגדרות מגיעים רק למחוברות (`/me`). השינוי עצמו – במסך "הגדרות מערכת" (`PUT /settings/{key}`).
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import institution

router = APIRouter()


class InstitutionOut(BaseModel):
    name: str


@router.get("/institution", response_model=InstitutionOut)
def institution_public(db: Session = Depends(get_db)):
    return institution.public_info(db)
