"""הודעה לכל הכיתה (U10, #449): שליחה, תצוגה מקדימה של מספר הנמענות, "ההודעות ששלחתי" ו"מי ראתה".

הלוגיקה ב-services/class_messages.py. אותה נקודת שליחה משמשת גם את "שליחת הודעה לנבחרות" (#448): גוף עם
`student_ids` בלבד, בלי `targets`."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import STAFF, require_roles
from ..services import class_messages as svc

router = APIRouter(prefix="/class-messages", tags=["class-messages"])
SENDERS = require_roles(*STAFF)  # מרכזת (בתחום שלה), מזכירה ותפקיד-על (כל קבוצה)


class TargetIn(BaseModel):
    group_type: str  # home_class / specialization / institution
    group_id: int | None = None


class RecipientsIn(BaseModel):
    targets: list[TargetIn] = Field(default_factory=list)
    student_ids: list[int] = Field(default_factory=list)  # תלמידות שנבחרו אחת אחת (גם הפעולה המרוכזת, #448)


class ClassMessageIn(RecipientsIn):
    title: str
    body: str | None = None
    email: bool = False
    call: bool = False
    call_text: str | None = None  # הטקסט שמוקרא; חובה כש-call, עד messages.call_max_chars תווים


def _targets(body: RecipientsIn) -> list[dict]:
    return [t.model_dump() for t in body.targets]


@router.get("/options")
def class_message_options(user: User = Depends(SENDERS), db: Session = Depends(get_db)):
    """הקבוצות שאפשר לשלוח אליהן, עם מספר התלמידות, ואורך הצינתוק המרבי."""
    from ..services import app_settings
    return {"groups": svc.options(db, user), "call_max_chars": int(app_settings.get("messages.call_max_chars", db))}


@router.post("/preview")
def class_message_preview(body: RecipientsIn, user: User = Depends(SENDERS), db: Session = Depends(get_db)):
    """"ההודעה תישלח ל-47 תלמידות": כמה תלמידות יקבלו, בלי כפילויות. בודקת הרשאה כמו השליחה, ולא שומרת כלום."""
    students, _ = svc.resolve(db, user, _targets(body), body.student_ids)
    return {"count": len(students), "with_phone": sum(1 for s in students if s.phone)}


@router.post("")
def send_class_message(body: ClassMessageIn, user: User = Depends(SENDERS), db: Session = Depends(get_db)):
    msg = svc.send(db, user, body.title, body.body, _targets(body), body.student_ids,
                   email=body.email, call=body.call, call_text=body.call_text)
    db.commit()
    return svc.summary(msg)


@router.get("")
def my_class_messages(user: User = Depends(SENDERS), db: Session = Depends(get_db)):
    """ההודעות ששלחתי, מהחדשה לישנה, עם כמה ראו."""
    return svc.mine(db, user)


@router.get("/{mid}")
def class_message_detail(mid: int, user: User = Depends(SENDERS), db: Session = Depends(get_db)):
    """הודעה אחת: מי ראתה ומי עוד לא. השולחת, או מזכירה ותפקיד-על."""
    return svc.detail(svc.get_visible(db, user, mid))
