"""שעון מרכזי, כדי שבדיקות יוכלו לזייף זמן."""
from collections.abc import Iterator
from contextlib import contextmanager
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


@contextmanager
def frozen(value: datetime | None) -> Iterator[None]:
    """שעון מזויף זמני (None = בלי שינוי). מחזיר את השעון הקודם ביציאה."""
    global _fake_now
    if value is None:
        yield
        return
    prev = _fake_now
    _fake_now = value
    try:
        yield
    finally:
        _fake_now = prev


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
