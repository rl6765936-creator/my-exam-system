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
from xml.sax.saxutils import escape
from abc import ABC, abstractmethod
from datetime import datetime

import httpx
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


class TwilioVoiceProvider(VoiceProvider):
    """Twilio: שיחה מוקלטת (TwiML Say בעברית) דרך ה-REST API. ההגדרות רק ממשתני סביבה.

    TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER (פורמט E.164, למשל +15551234567).
    חשבון ניסיון (trial): מתקשר רק למספרים מאומתים, כ-75 דקות בסך הכול, ו-Twilio מקריאה בתחילת
    השיחה הודעת ניסיון. כל שגיאה של Twilio הופכת ל-VoiceError ברור, ו-place_call מסמן failed.
    Twilio לא מתזמנת שיחה לעתיד: התזמון אצלנו (place_call שומרת, deliver_due שולחת כשהזמן מגיע).
    """

    name = "twilio"
    api_base = "https://api.twilio.com/2010-04-01"
    timeout = 15.0

    # סטטוס Twilio -> סטטוס פנימי
    _STATUS = {"queued": "scheduled", "ringing": "scheduled", "in-progress": "sent", "completed": "sent",
               "busy": "failed", "no-answer": "failed", "failed": "failed", "canceled": "failed"}

    def __init__(self) -> None:
        self.sid = settings.twilio_account_sid
        self.token = settings.twilio_auth_token
        self.from_number = settings.twilio_from_number
        missing = [n for n, v in (("TWILIO_ACCOUNT_SID", self.sid), ("TWILIO_AUTH_TOKEN", self.token),
                                  ("TWILIO_FROM_NUMBER", self.from_number)) if not v]
        if missing:
            raise VoiceError("חסרים משתני סביבה: " + ", ".join(missing))

    @staticmethod
    def _error(resp: httpx.Response) -> VoiceError:
        try:
            data = resp.json()
        except ValueError:
            data = {}
        msg = str(data.get("message") or resp.text or "")[:300]
        code = data.get("code")
        hint = ""
        if code == 21219 or "unverified" in msg.lower() or "trial" in msg.lower():
            hint = " (חשבון ניסיון: אפשר להתקשר רק למספר מאומת ב-Twilio)"
        return VoiceError(f"Twilio {resp.status_code} code={code}: {msg}{hint}")

    def schedule_call(self, phone: str, message: str, at: datetime | None = None) -> str:
        twiml = f'<Response><Say language="he-IL">{escape(message)}</Say></Response>'
        try:
            resp = httpx.post(f"{self.api_base}/Accounts/{self.sid}/Calls.json", auth=(self.sid, self.token),
                              data={"To": phone, "From": self.from_number, "Twiml": twiml}, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise VoiceError(f"שגיאת רשת מול Twilio: {exc.__class__.__name__}") from None
        if resp.status_code >= 400:
            raise self._error(resp)
        try:
            return str(resp.json()["sid"])
        except (ValueError, KeyError):
            raise VoiceError("תשובה לא תקינה מ-Twilio") from None

    def get_status(self, provider_ref: str) -> str:
        try:
            resp = httpx.get(f"{self.api_base}/Accounts/{self.sid}/Calls/{provider_ref}.json",
                             auth=(self.sid, self.token), timeout=self.timeout)
            if resp.status_code >= 400:
                log.warning("twilio status check failed: %s", resp.status_code)
                return SCHEDULED
            return self._STATUS.get(resp.json().get("status"), SCHEDULED)
        except (httpx.HTTPError, ValueError):
            return SCHEDULED  # לא ידוע: נשאר מתוזמן ונבדק שוב


# רישום הספקים. ספק אמיתי נוסף כאן, עם השם שלו כערך של CALLER_BACKEND.
PROVIDERS: dict[str, type[VoiceProvider]] = {
    DummyVoiceProvider.name: DummyVoiceProvider,
    TwilioVoiceProvider.name: TwilioVoiceProvider,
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
    if at is not None and at > now():
        # עתיד: רק נשמרת (scheduled, בלי provider_ref). deliver_due שולחת כשהזמן מגיע (אצלנו, לא אצל הספק)
        entry.updated_at = now()
        db.flush()
        return SCHEDULED
    _deliver(db, entry, p)
    return entry.status


def _deliver(db: Session, entry: CallLog, p: VoiceProvider) -> None:
    """מוציאה שיחה דרך הספק: ניסיון ועוד ניסיון חוזר אחד. כישלון כפול: failed והתראה למזכירות."""
    for _ in range(MAX_ATTEMPTS):
        entry.attempts += 1
        try:
            entry.provider_ref = p.schedule_call(entry.phone, entry.text, None)
        except Exception as exc:  # כל כישלון של הספק נחשב ניסיון שנכשל
            entry.error = str(exc)[:500] or exc.__class__.__name__
            log.warning("call attempt %s failed (log id %s): %s", entry.attempts, entry.id, exc)
            continue
        entry.error = None
        entry.status = p.get_status(entry.provider_ref)
        break
    else:
        entry.status = FAILED
        _report_failure(db, entry)
    entry.updated_at = now()
    db.flush()


def deliver_due(db: Session) -> dict:
    """משימה מחזורית: שולחת שיחות שתוזמנו לעתיד והגיע זמנן (scheduled, בלי provider_ref, scheduled_at <= עכשיו).

    בטוחה לשני Workers: כל שורה ננעלת (FOR UPDATE SKIP LOCKED) ונשלחת פעם אחת, כי אחרי השליחה יש לה
    provider_ref או סטטוס failed ולכן היא כבר לא נבחרת. הספק נלקח מהשורה, לא מההגדרה הנוכחית.
    """
    out = {"sent": 0, "failed": 0}
    ids = [r[0] for r in db.query(CallLog.id).filter(
        CallLog.status == SCHEDULED, CallLog.provider_ref.is_(None), CallLog.attempts == 0,
        CallLog.scheduled_at <= now()).order_by(CallLog.scheduled_at, CallLog.id).all()]
    for call_id in ids:
        entry = (db.query(CallLog).filter(CallLog.id == call_id, CallLog.status == SCHEDULED,
                                          CallLog.provider_ref.is_(None), CallLog.attempts == 0)
                 .with_for_update(skip_locked=True).one_or_none())
        if entry is None:
            continue  # נשלחה או ננעלה על ידי Worker אחר
        cls = PROVIDERS.get(entry.provider or "")
        try:
            p = cls() if cls else provider()
        except Exception as exc:
            entry.attempts = MAX_ATTEMPTS
            entry.error = str(exc)[:500]
            entry.status = FAILED
            _report_failure(db, entry)
            out["failed"] += 1
            continue
        _deliver(db, entry, p)
        out["failed" if entry.status == FAILED else "sent"] += 1
    return out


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
