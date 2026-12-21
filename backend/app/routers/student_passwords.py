"""סיסמאות זמניות לכיתות אם שלמות, ופתקים להדפסה (U13, #454).

הרשאה כמו "איפוס סיסמה" לתלמידה אחת: מזכירות בלבד (כולל מזכירה שהיא גם תפקיד-על).
התהליך: בחירת כיתות → בדיקה (כמה תלמידות, כמה סיסמאות קיימות יוחלפו) → אישור → יצירה.
הסיסמאות מוחזרות פעם אחת, בתשובה שלא נשמרת במטמון, ולא נשמרות גלויות בשום מקום (החלטה 1640).
"""
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import HomeClass, Role, User
from ..security import bad, require_roles
from ..services import student_passwords as sp

router = APIRouter()

SECRETARY = Depends(require_roles(Role.secretary))


class SelectionIn(BaseModel):
    home_class_ids: list[int] = Field(default_factory=list)
    only_without_account: bool = False  # רק תלמידות שעוד אין להן חשבון פעיל


class CreateIn(SelectionIn):
    # מספר התלמידות שהמזכירה ראתה באישור. אם הרשימה השתנתה מאז – 409, ובודקים שוב
    expected_count: int


def _selection(db: Session, body: SelectionIn) -> tuple[list[sp.Target], list[str]]:
    ids = sorted(set(body.home_class_ids))
    if not ids:
        bad("צריך לבחור לפחות כיתת אם אחת")
    classes = db.query(HomeClass).filter(HomeClass.id.in_(ids)).order_by(HomeClass.name).all()
    if len(classes) != len(ids):
        bad("אחת מכיתות האם שנבחרו לא קיימת")
    return sp.select_targets(db, ids, body.only_without_account), [c.name for c in classes]


@router.get("/student-passwords/classes")
def password_classes(user: User = SECRETARY, db: Session = Depends(get_db)):
    """כיתות האם לבחירה, עם מספר התלמידות ומספר החשבונות הפעילים בכל כיתה."""
    return sp.class_summary(db)


@router.post("/student-passwords/preview")
def preview_passwords(body: SelectionIn, user: User = SECRETARY, db: Session = Depends(get_db)):
    """כמה סיסמאות ייווצרו, וכמה מהן יחליפו סיסמה קיימת. לא משנה כלום."""
    targets, names = _selection(db, body)
    return {"count": len(targets), "replacing": sum(1 for t in targets if sp.has_password(t.user)),
            "home_classes": names}


@router.post("/student-passwords")
def create_passwords(body: CreateIn, response: Response, user: User = SECRETARY, db: Session = Depends(get_db)):
    """יצירת סיסמאות זמניות לכל התלמידות שנבחרו. מחזירה את הפתקים להדפסה – פעם אחת בלבד."""
    targets, names = _selection(db, body)
    if not targets:
        bad("אין תלמידות שצריך ליצור להן סיסמה בבחירה הזו")
    if len(targets) != body.expected_count:
        raise HTTPException(409, {"code": "selection_changed",
                                  "message_he": "רשימת התלמידות השתנתה מאז הבדיקה. כדאי לבדוק שוב לפני היצירה",
                                  "details": {"count": len(targets)}})
    created = sp.create_for(db, targets, user, class_names=names, only_without_account=body.only_without_account)
    db.commit()
    # הסיסמאות בתשובה: לא לשמור במטמון של הדפדפן או של שרת ביניים
    response.headers["Cache-Control"] = "no-store"
    return {
        "count": len(created),
        "notes": [{"student_id": t.student.id, "full_name": t.student.full_name,
                   "home_class": t.student.home_class.name if t.student.home_class else None,
                   "login": t.student.national_id, "temp_password": temp} for t, temp in created],
    }
