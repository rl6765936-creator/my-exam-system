"""מתאם לספק שיחות מוקלטות – צינתוק (SH-06, אפיון טכנולוגי §8.2).

הספק האמיתי עוד לא נבחר (שאלה טכנית 1). כל הקוד במערכת מדבר רק עם הממשק `VoiceProvider`,
ובחירת המימוש נעשית בהגדרה `CALLER_BACKEND` (`config.settings.caller_backend`).
איך מחברים ספק אמיתי: ראו README, "ספק שיחות (צינתוק)".

המתאם לא נוגע במסד. את הרישום לטבלה, הניסיון החוזר והדיווח למזכירות עושה `services/voice.py`.
"""
from __future__ import annotations

import logging
import uuid
from abc import ABC, abstractmethod
from datetime import datetime

log = logging.getLogger("voice")

# סטטוסים שהמתאם מחזיר מ-get_status
QUEUED = "queued"  # הספק קיבל את השיחה, היא עוד לא יצאה או שהתוצאה עוד לא ידועה
SENT = "sent"  # השיחה נמסרה
FAILED = "failed"  # השיחה נכשלה (אין מענה, מספר שגוי, תקלה אצל הספק)
STATUSES = (QUEUED, SENT, FAILED)


class VoiceProviderError(Exception):
    """הספק דחה את הבקשה או לא היה זמין. נספר כניסיון שנכשל."""


class VoiceProvider(ABC):
    """ממשק אחד לכל ספק שיחות."""

    name: str = "abstract"

    @abstractmethod
    def schedule_call(self, phone: str, message: str, at: datetime) -> str:
        """מתזמן שיחה מוקלטת למספר `phone`, עם טקסט להקראה `message`, לשעה `at` (שעון ישראל).

        מחזיר provider_ref: המזהה של השיחה אצל הספק. זורק VoiceProviderError אם הספק דחה את הבקשה.
        """

    @abstractmethod
    def get_status(self, provider_ref: str) -> str:
        """הסטטוס הנוכחי של שיחה אצל הספק: QUEUED / SENT / FAILED."""


class DummyVoiceProvider(VoiceProvider):
    """מימוש דמה לפיתוח ולבדיקות: רק כותב ללוג, ושום שיחה לא יוצאת.

    כל שיחה "נמסרת" מיד. לבדיקות: מספר שמופיע ב-`fail_phones` נכשל בכל ניסיון,
    ו-`fail_next` גורם ל-N הניסיונות הבאים להיכשל (כדי לבדוק ניסיון חוזר).
    """

    name = "dummy"

    def __init__(self) -> None:
        self.fail_phones: set[str] = set()
        self.fail_next = 0
        self.calls: dict[str, dict] = {}

    def schedule_call(self, phone: str, message: str, at: datetime) -> str:
        ref = f"dummy-{uuid.uuid4().hex[:12]}"
        failed = phone in self.fail_phones or self.fail_next > 0
        if self.fail_next > 0:
            self.fail_next -= 1
        self.calls[ref] = {"phone": phone, "message": message, "at": at, "status": FAILED if failed else SENT}
        log.info("CALL (dummy) ref=%s to=%s at=%s text=%s", ref, phone, at.isoformat(timespec="minutes"), message)
        return ref

    def get_status(self, provider_ref: str) -> str:
        # מזהה לא מוכר (למשל אחרי אתחול השרת): מבחינת הדמה השיחה נמסרה
        return self.calls.get(provider_ref, {}).get("status", SENT)


_dummy = DummyVoiceProvider()
_override: VoiceProvider | None = None


def get_provider() -> VoiceProvider:
    """המתאם הפעיל לפי ההגדרה `caller_backend`. ספק אמיתי נרשם כאן כשייבחר."""
    if _override is not None:
        return _override
    from ..config import settings

    backend = (settings.caller_backend or "dummy").lower()
    if backend == "dummy":
        return _dummy
    raise VoiceProviderError(f"unknown CALLER_BACKEND: {backend!r}")


def set_provider(provider: VoiceProvider | None) -> None:
    """החלפת המתאם (לבדיקות). None מחזיר להגדרה."""
    global _override
    _override = provider
