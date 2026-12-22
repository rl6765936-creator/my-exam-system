"""עוזרת חכמה לצוות: `POST /api/assistant` (אפיון §8.9, החלטה 1740). הלוגיקה וההרשאות – `services/assistant.py`.

העוזרת לא שומרת ולא משנה כלום: היא מחזירה לאן לעבור ומה למלא. השמירה עצמה – בטופס, עם כל הבדיקות הרגילות.
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import STAFF, require_roles
from ..services import assistant as svc

router = APIRouter()

UNAVAILABLE = "העוזרת לא זמינה כרגע"
TOO_LONG = f"אפשר לכתוב עד {svc.MAX_TEXT} תווים. כדאי לקצר את המשפט"
TOO_MANY = "יותר מדי בקשות, אפשר לנסות שוב בעוד דקה"
MAX_BODY_TEXT = 1000  # בקשה ענקית נחסמת כבר בקליטה (422). מעל 200 ועד 1000 – 400 בעברית

# הגבלת קצב: עד RATE_LIMIT בקשות ב-RATE_WINDOW שניות לכל משתמשת. בזיכרון של התהליך (פשוט; כל תהליך סופר לעצמו)
RATE_LIMIT = 20
RATE_WINDOW = 60.0
_hits: defaultdict[int, deque[float]] = defaultdict(deque)
_hits_lock = threading.Lock()
_now = time.monotonic  # בבדיקות מחליפים בשעון מזויף


def _rate_ok(user_id: int) -> bool:
    """רושמת את הבקשה ומחזירה False אם המשתמשת כבר הגיעה למכסה בדקה האחרונה (בקשה שנחסמה לא נספרת)."""
    now = _now()
    with _hits_lock:
        q = _hits[user_id]
        while q and now - q[0] >= RATE_WINDOW:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            return False
        q.append(now)
        return True


def reset_rate_limit() -> None:
    with _hits_lock:
        _hits.clear()


class AssistantIn(BaseModel):
    # עד MAX_TEXT תווים (200). הבדיקה בנקודת הקצה, כדי שהשגיאה תהיה 400 בעברית; Field חוסם רק בקשה ענקית
    text: str = Field(max_length=MAX_BODY_TEXT)


class AssistantPrefill(BaseModel):
    """הערכים למסך היעד (עוברים ב-state של הניווט, לא בכתובת). רק מה שמולא מופיע."""
    search: str | None = None  # מסך התלמידות: שם; בקשות השלמה לפי ת"ז: ת"ז
    type: str | None = None
    title: str | None = None
    subject_id: int | None = None
    group: str | None = None  # כמו בטופס: home_class:3 / specialization:2 / institution:
    date: str | None = None
    time: str | None = None
    duration_hours: float | None = None
    teacher_name: str | None = None
    description: str | None = None
    on_behalf_of: int | None = None  # מזכירה: המרכזת של המקצוע שנמצא


class AssistantOut(BaseModel):
    action: str  # create_event / find_student / check_debts / navigate / none
    link: str | None  # הנתיב בלקוח. None = נשארים במקום, ומציגים את message
    prefill: AssistantPrefill | None
    filled: list[str]  # שמות השדות שמולאו, בעברית
    missing: list[str]  # מה שנאמר ולא נמצא (נשאר ריק)
    message: str


@router.post("/assistant", response_model=AssistantOut)
def ask_assistant(body: AssistantIn, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    """משפט חופשי ← פעולה מותרת, קישור ושדות ממולאים. ארוך מ-200 תווים – 400. יותר מ-20 בקשות בדקה – 429.
    שירות ה-AI לא זמין – 503."""
    if not _rate_ok(user.id):
        raise HTTPException(429, {"code": "too_many_requests", "message_he": TOO_MANY})
    if len(body.text.strip()) > svc.MAX_TEXT:
        raise HTTPException(400, {"code": "text_too_long", "message_he": TOO_LONG})
    try:
        return svc.interpret(db, user, body.text)
    except svc.AssistantUnavailable:
        raise HTTPException(503, {"code": "assistant_unavailable", "message_he": UNAVAILABLE}) from None
