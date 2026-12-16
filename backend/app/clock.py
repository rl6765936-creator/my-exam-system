"""שעון מרכזי, כדי שבדיקות יוכלו לזייף זמן."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

_TZ = ZoneInfo("Asia/Jerusalem")
_fake_now: datetime | None = None


def now() -> datetime:
    if _fake_now is not None:
        return _fake_now
    return datetime.now(_TZ).replace(tzinfo=None)


def today() -> date:
    return now().date()


def set_fake_now(value: datetime | None) -> None:
    global _fake_now
    _fake_now = value


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
