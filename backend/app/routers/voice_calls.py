"""צינתוקים לפני מבחן השלמה (M6, #159; טכנולוגי §10.2): רשימה וביטול על ידי המרכזת."""
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..clock import today
from ..db import get_db
from ..models import Role, User, VoiceCall, VoiceCallItem, VoiceCallStatus
from ..security import acting_ids, forbid, is_secretary, require_roles
from ..services import voice_calls as svc
from ..services.util import fmt_time

router = APIRouter(prefix="/voice-calls", tags=["voice-calls"])
VIEWERS = require_roles(Role.coordinator, Role.secretary)  # מזכירת-על נחשבת מזכירה
COORD = require_roles(Role.coordinator)


def _item_out(it: VoiceCallItem, mine: bool) -> dict:
    d = it.debt_of
    slot = it.request.slot if it.request is not None else None
    return {"id": it.id, "event": d.event.title, "subject": d.subject.name if d.subject else None,
            "slot_date": slot.date.isoformat() if slot else None, "slot_time": fmt_time(slot.time) if slot else None,
            "cancelled": it.cancelled, "mine": mine}


def _call_out(db: Session, call: VoiceCall, ids: set[int] | None) -> dict | None:
    """ids=None: רואה הכול (מזכירה). אחרת – רק המבחנים של המרכזת ושל מי שהיא מחליפה (`svc.owns_item`, אותה
    בדיקה כמו ההתראה והביטול, החלטה 922); אין כאלה = לא מופיע.
    send_date ו-send_time: מועד השליחה בפועל, גם כשהוא זז למוצאי שבת או חג (החלטה 1100)."""
    items = [it for it in call.items if ids is None or svc.owns_item(db, ids, it)]
    if not items:
        return None
    at = svc.send_at(db, call)
    return {"id": call.id, "student": call.student.full_name, "send_date": at.date().isoformat(),
            "send_time": fmt_time(at.time()), "morning": call.send_morning, "kind": call.kind.value, "status": call.status.value,
            "cancelled_by": call.cancelled_by_id, "error": call.error,
            "items": [_item_out(it, ids is not None) for it in items],
            "can_cancel": ids is not None and call.status == VoiceCallStatus.planned
            and any(not it.cancelled for it in items)}


@router.get("")
def list_voice_calls(status: Literal["planned", "recent"] = Query("planned"), user: User = Depends(VIEWERS),
                     db: Session = Depends(get_db)):
    """planned – הצינתוקים המתוכננים; recent – גם מה שנשלח, נכשל או בוטל ב-14 הימים האחרונים.
    מרכזת רואה רק מבחנים במקצועות שלה (גם כשהיא מחליפה), מזכירה רואה הכול."""
    ids = None if is_secretary(user) else acting_ids(db, user)
    q = db.query(VoiceCall).order_by(VoiceCall.send_date, VoiceCall.id)
    if status == "planned":
        q = q.filter(VoiceCall.status == VoiceCallStatus.planned)
    else:
        q = q.filter(VoiceCall.send_date >= today() - timedelta(days=14))
    return [o for c in q.all() if (o := _call_out(db, c, ids))]


@router.post("/{call_id}/cancel")
def cancel_voice_call(call_id: int, user: User = Depends(COORD), db: Session = Depends(get_db)):
    """המרכזת מבטלת את הצינתוק של המבחנים שלה (042). לא נשלחת הודעה לתלמידה."""
    call = db.get(VoiceCall, call_id)
    if call is None:
        raise HTTPException(404, "הצינתוק לא נמצא")
    ids = acting_ids(db, user)
    if not any(svc.owns_item(db, ids, it) for it in call.items):
        forbid("רק מרכזת המבחן יכולה לבטל צינתוק")
    if call.status != VoiceCallStatus.planned:
        raise HTTPException(409, "אפשר לבטל רק צינתוק שעוד לא יצא")
    if not svc.cancel_by_coordinator(db, call, user):
        raise HTTPException(409, "הצינתוק כבר בוטל")
    db.commit()
    return _call_out(db, call, ids)
