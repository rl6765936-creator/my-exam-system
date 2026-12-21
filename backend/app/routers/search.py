"""חיפוש מהיר לצוות: `GET /api/search?q=` (U6, #445). הלוגיקה וההרשאות לכל סוג – `services/quick_search.py`."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import STAFF, require_roles
from ..services import quick_search as svc

router = APIRouter()


class SearchItemOut(BaseModel):
    kind: str  # student / event / group / user
    id: int
    title: str
    sub: str | None  # תלמידה: כיתת האם; אירוע: סוג, מקצוע וסטטוס; קבוצה: home_class / specialization; משתמשת: תפקיד
    link: str  # הנתיב בלקוח, לפי התפקיד של מי שמחפשת
    prefill: str | None  # ערך לשדה החיפוש במסך היעד (עובר ב-state של הניווט, לא בכתובת)
    national_id: str | None  # תלמידה בלבד. מוצג בלקוח רק דרך maskNationalId
    date: str | None  # אירוע בלבד


class SearchOut(BaseModel):
    q: str  # הטקסט אחרי נרמול
    students: list[SearchItemOut]
    events: list[SearchItemOut]
    groups: list[SearchItemOut]
    users: list[SearchItemOut]


@router.get("/search", response_model=SearchOut)
def quick_search(q: str = "", user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    """עד 8 תוצאות לכל סוג, רק מה שמותר למשתמשת לראות. פחות מ-2 תווים – תשובה ריקה."""
    return svc.search(db, user, q)
