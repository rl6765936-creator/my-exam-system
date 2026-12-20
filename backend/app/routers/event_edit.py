"""E6 (#155): הסרת קובץ מאירוע (חלק מתיקון הפרטים, 077) והיסטוריה לפי ישות – GET /audit (088, טכנולוגי §10.2).

תיקון הפרטים עצמו: PATCH /events/{id}/details ב-routers/events.py, והלוגיקה ב-services/event_edit.py.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import EventFile, StoredFile, User
from ..security import STAFF, WORKERS, require_roles
from ..services import event_edit
from .events import _get_event, _manage, generic_history

router = APIRouter()


@router.delete("/events/{eid}/files/{fid}")
def remove_event_file(eid: int, fid: int, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """הסרת קובץ מצורף מהאירוע. רק מי שמנהלת את האירוע (can_manage_event). הקובץ עצמו נשאר (החלטה 529)."""
    e = _get_event(db, eid)
    _manage(db, user, e)
    event_edit.require_files_editable(e)  # אירוע שבוטל: 400 (FIX61, החלטה 1312)
    link = db.get(EventFile, (eid, fid))
    if link is None:
        raise HTTPException(404, "הקובץ לא מצורף לאירוע")
    f = db.get(StoredFile, fid)
    db.delete(link)
    event_edit.record_file(db, e, user, old={"file": f.name if f else str(fid)})
    db.commit()
    return {"ok": True}


@router.get("/audit")
def audit(entity: str, entity_id: int, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    """היסטוריית ישות לפי טכנולוגי §10.2 – אותה תשובה כמו GET /history/{סוג}/{מזהה} (החלטה 530): מהישנה לחדשה,
    עם מי, מתי, קודם וחדש, סיבה, מאשרת, מי הקלידה, ו-changes – כל שדה בעברית. ההרשאה: history.can_view."""
    return generic_history(entity, entity_id, user, db)
