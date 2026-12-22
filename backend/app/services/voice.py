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
import re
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


def normalize_il_phone(raw: str, allow_hidden: bool = False) -> str:
    """מספר ישראלי לפורמט שהממשק של Micropay מצפה לו: ספרות בלבד, פורמט מקומי (05XXXXXXXX), בלי +972.

    מקבל +972-50-123-4567, 972501234567, 00972501234567, 050-123-4567 ו-501234567. מספר לא תקין: VoiceError.
    allow_hidden: "0" = מספר חסוי (רק בשדה from).
    """
    digits = re.sub(r"[\s\-().]", "", raw or "")
    if digits.startswith("+"):
        digits = digits[1:]
    if not digits.isdigit():
        raise VoiceError("מספר טלפון לא תקין")
    if allow_hidden and digits == "0":
        return digits
    if digits.startswith("00972"):
        digits = digits[5:]
    elif digits.startswith("972"):
        digits = digits[3:]
    if not digits.startswith("0"):
        digits = "0" + digits
    if not re.fullmatch(r"0\d{8,9}", digits):
        raise VoiceError("מספר טלפון לא תקין")
    return digits


class MicropayVoiceProvider(VoiceProvider):
    """Micropay (ישראלי): צינתוק עם הקראת טקסט בעברית (TTS), עובד גם בטלפון כשר. ההגדרות רק ממשתני סביבה.

    MICROPAY_TOKEN (סוד; טוקן עם הרשאת "שירותי טלפוניה"), MICROPAY_FROM (מספר שולח מזוהה),
    MICROPAY_VOICE (male/female, ברירת מחדל male), MICROPAY_BASE_URL (ברירת מחדל https://www.micropay.co.il).
    שליחה: POST JSON (UTF-8, בלי קידוד URL) אל /extApi/scheduleVms.php עם tts. הטוקן נשלח בגוף הבקשה ולא בכתובת,
    כדי שלא יופיע בלוגים. שאילתת סטטוס: /extApi/taskStatus.php לפי taskId שחזר בשליחה.
    התזמון אצלנו (place_call שומרת, deliver_due שולחת כשהזמן מגיע): לא משתמשים בפרמטרי התזמון של Micropay.
    """

    name = "micropay"
    send_path = "/extApi/scheduleVms.php"
    status_path = "/extApi/taskStatus.php"
    timeout = 15.0
    max_tts_chars = 1000
    desc = "צינתוק ממערכת ניהול המבחנים"

    # סטטוס קמפיין ב-Micropay -> סטטוס פנימי. "done" = הקמפיין הסתיים (לא בהכרח שהיא ענתה: אין אצלם סטטוס לכל מספר)
    _STATUS = {"pending": "scheduled", "running": "scheduled", "stop": "scheduled", "done": "sent",
               "empty": "failed", "cancel": "failed", "error": "failed", "noMsgLeft": "failed",
               "abort": "failed", "limit": "failed", "na": "failed"}

    def __init__(self) -> None:
        self.token = settings.micropay_token
        self.from_number = settings.micropay_from
        self.voice = (settings.micropay_voice or "male").lower()
        self.base = (settings.micropay_base_url or "").rstrip("/")
        missing = [n for n, v in (("MICROPAY_TOKEN", self.token), ("MICROPAY_FROM", self.from_number)) if not v]
        if missing:
            raise VoiceError("חסרים משתני סביבה: " + ", ".join(missing))
        if self.voice not in ("male", "female"):
            raise VoiceError("MICROPAY_VOICE חייב להיות male או female")
        self.from_number = normalize_il_phone(str(self.from_number), allow_hidden=True)

    def _post(self, path: str, body: dict) -> dict:
        """POST JSON ל-Micropay ומחזיר את התשובה. כל תקלה הופכת ל-VoiceError (בלי הטוקן בהודעה)."""
        try:
            resp = httpx.post(self.base + path, json={"token": self.token, **body}, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise VoiceError(f"שגיאת רשת מול Micropay: {exc.__class__.__name__}") from None
        try:
            data = resp.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            # תשובת טקסט: "ERROR --> Description: ..." או תקלה בשרת
            text = str(resp.text or "")[:200].replace(str(self.token), "***")
            raise VoiceError(f"Micropay {resp.status_code}: תשובה לא תקינה {text}".strip())
        info = data.get("data") if isinstance(data.get("data"), dict) else {}
        if resp.status_code >= 400 or data.get("status") != 1 or data.get("message") != "OK":
            desc = str(info.get("description") or data.get("message") or "")[:300].replace(str(self.token), "***")
            raise VoiceError(f"Micropay {resp.status_code} {data.get('message')}: {desc}".strip())
        return info

    def schedule_call(self, phone: str, message: str, at: datetime | None = None) -> str:
        text = (message or "").strip()
        if not text:
            raise VoiceError("אין טקסט להקראה")
        if len(text) > self.max_tts_chars:
            log.warning("micropay: text truncated from %s to %s chars", len(text), self.max_tts_chars)
            text = text[:self.max_tts_chars]
        info = self._post(self.send_path, {
            "desc": self.desc, "from": self.from_number, "list": normalize_il_phone(phone),
            "tts": text, "lang": "he", "gender": self.voice})
        task_id = info.get("taskId")
        if not task_id:
            raise VoiceError("תשובה לא תקינה מ-Micropay: חסר taskId")
        return str(task_id)

    def get_status(self, provider_ref: str) -> str:
        try:
            info = self._post(self.status_path, {"tid": provider_ref})
        except VoiceError as exc:
            log.warning("micropay status check failed: %s", exc)
            return SCHEDULED  # לא ידוע: נשאר מתוזמן ונבדק שוב
        return self._STATUS.get(str(info.get("taskStatus")), SCHEDULED)


# רישום הספקים. ספק אמיתי נוסף כאן, עם השם שלו כערך של CALLER_BACKEND.
PROVIDERS: dict[str, type[VoiceProvider]] = {
    DummyVoiceProvider.name: DummyVoiceProvider,
    TwilioVoiceProvider.name: TwilioVoiceProvider,
    MicropayVoiceProvider.name: MicropayVoiceProvider,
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
