"""שליחת שיחות מוקלטות (צינתוק) ורישום שלהן (SH-06, אפיון טכנולוגי §5.7, §8.2).

- כל שיחה נרשמת ב-`call_log`: למי (תלמידה או משתמשת, ומספר), מתי, מה הוקרא, סטטוס, ניסיונות.
- השליחה רק דרך המתאם `integrations.voice.VoiceProvider` (דמה בפיתוח ובבדיקות).
- כישלון: ניסיון חוזר אחד (`settings.voice_retries`), ואז `failed` ודיווח למזכירות.
- שיחה שהספק עוד לא סיים (`queued`) נבדקת שוב ב-`refresh_calls` (משימה מתוזמנת).
"""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy.orm import Session

from ..clock import now
from ..config import settings
from ..integrations import voice as vp
from ..models import CallLog, Student, User
from .history import record
from .notify import notify, secretaries

log = logging.getLogger("voice")


def place_call(db: Session, phone: str | None, text: str, ref: str | None = None, *,
               student: Student | None = None, user: User | None = None,
               at: datetime | None = None) -> CallLog | None:
    """שולחת שיחה ורושמת אותה. בלי מספר טלפון אין שיחה (מחזירה None)."""
    if not phone:
        return None
    row = CallLog(phone=phone, text=text, ref=ref, status=vp.QUEUED, attempts=0,
                  student_id=student.id if student else None, user_id=user.id if user else None,
                  scheduled_at=at or now())
    db.add(row)
    _attempt(db, row)
    db.flush()
    return row


def _attempt(db: Session, row: CallLog) -> None:
    """ניסיון שליחה אחד, ובדיקת סטטוס מיידית (המתאם המדומה עונה מיד)."""
    row.attempts = (row.attempts or 0) + 1
    try:
        provider = vp.get_provider()
        row.provider = provider.name
        row.provider_ref = provider.schedule_call(row.phone, row.text, row.scheduled_at or now())
        status = provider.get_status(row.provider_ref)
        row.error = None
    except vp.VoiceProviderError as exc:
        log.warning("voice provider error: %s", exc)
        status, row.error = vp.FAILED, str(exc)
    _apply(db, row, status)


def _apply(db: Session, row: CallLog, status: str) -> None:
    if status not in vp.STATUSES:
        status = vp.QUEUED
    if status != vp.FAILED:
        row.status = status
        return
    if row.attempts < 1 + settings.voice_retries:
        row.scheduled_at = now()
        _attempt(db, row)  # ניסיון חוזר
        return
    row.status = vp.FAILED
    db.flush()
    record(db, "call_log", row.id, "צינתוק נכשל", new={"phone": row.phone, "attempts": row.attempts,
                                                       "error": row.error})
    who = row.student.full_name if row.student else (row.user.full_name if row.user else row.phone)
    for s in secretaries(db):
        notify(db, s, "call_failed", f"צינתוק לא נמסר: {who}",
               body=f"הטלפון {row.phone}. נוסו {row.attempts} פעמים. נוסח השיחה: {row.text}",
               ref_type="call_log", ref_id=row.id)


def refresh_calls(db: Session) -> dict:
    """בדיקת סטטוס לשיחות שעוד ממתינות אצל הספק (משימה מתוזמנת)."""
    checked = 0
    for row in db.query(CallLog).filter(CallLog.status == vp.QUEUED, CallLog.provider_ref.isnot(None)).all():
        try:
            status = vp.get_provider().get_status(row.provider_ref)
        except vp.VoiceProviderError as exc:
            log.warning("voice status check failed: %s", exc)
            continue
        _apply(db, row, status)
        checked += 1
    db.commit()
    return {"checked": checked}
