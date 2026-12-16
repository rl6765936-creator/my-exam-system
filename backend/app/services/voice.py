"""ספק שיחות (צינתוק) – משימה 016, אפיון עסקי SH-06, אפיון טכנולוגי §8.2 ו-§5.7.

המערכת לא מדברת ישירות עם ספק. כל שיחה עוברת דרך המתאם VoiceProvider:
- schedule_call(phone, message, at) → provider_ref: מבקש מהספק להוציא שיחה מוקלטת (הקראת טקסט).
- get_status(provider_ref) → סטטוס: scheduled / sent / failed.

הספק נבחר לפי ההגדרה CALLER_BACKEND (ברירת מחדל dummy). הספק האמיתי עוד לא נבחר
(אפיון טכנולוגי, שאלה טכנית 1). איך מחברים ספק אמיתי – ב-README, בפרק "ספק שיחות".

כל שיחה נרשמת בטבלה call_log: למי (טלפון ותלמידה), מתי, מה הוקרא, סטטוס, מספר ניסיונות ושגיאה.
כישלון: ניסיון חוזר אחד. אם גם הוא נכשל – הסטטוס failed, והמזכירות מקבלות התראה.
"""
from __future__ import annotations

import logging
import uuid
from abc import ABC, abstractmethod
from datetime import datetime

from sqlalchemy.orm import Session

from ..clock import now
from ..config import settings
from ..models import CallLog

log = logging.getLogger("voice")

# סטטוסים של שיחה
SCHEDULED = "scheduled"  # הספק קיבל את השיחה, ועוד לא דיווח שיצאה
SENT = "sent"  # השיחה יצאה
FAILED = "failed"  # הספק נכשל גם בניסיון החוזר
NO_PHONE = "no_phone"  # אין מספר טלפון, לא נשלחה שיחה

# ניסיון ראשון ועוד ניסיון חוזר אחד (אפיון טכנולוגי §5.7)
MAX_ATTEMPTS = 2


class VoiceError(Exception):
    """הספק לא הצליח לקבל את השיחה. הודעת השגיאה נשמרת ב-call_log."""


class VoiceProvider(ABC):
    """ממשק לספק שיחות. ספק אמיתי יורש מהמחלקה הזו ומממש את שתי הפעולות."""

    name: str = "abstract"

    @abstractmethod
    def schedule_call(self, phone: str, message: str, at: datetime | None = None) -> str:
        """מבקש מהספק להוציא שיחה ל-phone עם הקראת message, בזמן at (None = עכשיו).

        מחזיר מזהה שיחה אצל הספק (provider_ref). בכישלון זורק VoiceError.
        """

    @abstractmethod
    def get_status(self, provider_ref: str) -> str:
        """מחזיר את הסטטוס העדכני של השיחה אצל הספק: scheduled / sent / failed."""


class DummyVoiceProvider(VoiceProvider):
    """ספק דמה לפיתוח ולבדיקות: לא מתקשר לאף אחד, רק כותב ללוג. כל שיחה "יוצאת" מיד."""

    name = "dummy"

    def schedule_call(self, phone: str, message: str, at: datetime | None = None) -> str:
        ref = f"dummy-{uuid.uuid4().hex[:12]}"
        log.info("CALL (dummy) to=%s at=%s ref=%s text=%s", phone, at or "now", ref, message)
        return ref

    def get_status(self, provider_ref: str) -> str:
        return SENT


# רישום הספקים. ספק אמיתי נוסף כאן, עם השם שלו כערך של CALLER_BACKEND.
PROVIDERS: dict[str, type[VoiceProvider]] = {
    DummyVoiceProvider.name: DummyVoiceProvider,
}


def provider() -> VoiceProvider:
    """הספק הפעיל לפי ההגדרה CALLER_BACKEND."""
    cls = PROVIDERS.get(settings.caller_backend)
    if cls is None:
        raise RuntimeError(f"ספק שיחות לא מוכר: {settings.caller_backend!r}. האפשרויות: {', '.join(PROVIDERS)}")
    return cls()


def _report_failure(db: Session, entry: CallLog) -> None:
    """שיחה שנכשלה פעמיים: התראה לכל המזכירות (אפיון טכנולוגי §5.7)."""
    from .notify import notify, secretaries  # ייבוא מאוחר, כדי למנוע ייבוא מעגלי

    who = entry.student.full_name if entry.student is not None else entry.phone
    for sec in secretaries(db):
        notify(db, sec, "call_failed", f"צינתוק לא יצא: {who}",
               body=f"טלפון {entry.phone}. הספק נכשל גם בניסיון החוזר. כדאי להתקשר אליה ידנית.\n{entry.text}",
               channels=("in_app",), urgent=True, ref_type="call_log", ref_id=entry.id)


def place_call(db: Session, phone: str | None, text: str, ref: str | None = None,
               student_id: int | None = None, at: datetime | None = None) -> str:
    """שולחת שיחה דרך הספק הפעיל ורושמת אותה ב-call_log. מחזירה את הסטטוס.

    ref – מזהה פנימי (למשל call-17 לצינתוק לפני מבחן השלמה). student_id – למי השיחה.
    at – מתי להוציא את השיחה (None = עכשיו).
    """
    if not phone:
        return NO_PHONE
    entry = CallLog(phone=phone, text=text, ref=ref, student_id=student_id,
                    scheduled_at=at or now(), status=SCHEDULED, attempts=0)
    db.add(entry)
    db.flush()

    p = provider()
    entry.provider = p.name
    for _ in range(MAX_ATTEMPTS):
        entry.attempts += 1
        try:
            entry.provider_ref = p.schedule_call(phone, text, at)
        except Exception as exc:  # כל כישלון של הספק נחשב ניסיון שנכשל
            entry.error = str(exc)[:500] or exc.__class__.__name__
            log.warning("call attempt %s failed (log id %s): %s", entry.attempts, entry.id, exc)
            continue
        entry.error = None
        entry.status = p.get_status(entry.provider_ref) if at is None else SCHEDULED
        break
    else:
        entry.status = FAILED
        _report_failure(db, entry)
    entry.updated_at = now()
    db.flush()
    return entry.status


def refresh_status(db: Session, entry: CallLog) -> str:
    """מעדכנת סטטוס של שיחה שתוזמנה מראש, לפי מה שהספק מדווח."""
    if entry.status != SCHEDULED or not entry.provider_ref:
        return entry.status
    p = PROVIDERS.get(entry.provider or "")
    if p is None:
        return entry.status
    status = p().get_status(entry.provider_ref)
    if status != entry.status:
        entry.status = status
        entry.updated_at = now()
        if status == FAILED:
            _report_failure(db, entry)
    return entry.status
