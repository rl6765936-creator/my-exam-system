"""שבת וחג: המערכת לא פועלת (החלטה 900).

זמן מנוחה = מהשעה `rest.start_time` ביום שלפני שבת או חג, עד השעה `rest.end_time` ביום האחרון ברצף
(שבת שצמודה לחג נחשבת רצף אחד). חג = יום מסוג "חג" בלוח המוסד (`institution_days`). חופשה לא נחשבת.

    is_rest_time(db)           # עכשיו זמן מנוחה?
    reopens_at(db)             # מתי המערכת חוזרת לפעול (None = היא פועלת עכשיו)
    closes_at(db, d)           # מתי המערכת נסגרת ביום d (ערב שבת או חג); None = לא נסגרת בו
    is_rest_day(db, d)         # שבת או חג (כל היום)
    last_open_day_before(db, d)  # היום האחרון לפני d שאינו שבת או חג

בזמן מנוחה: ה-API מחזיר 503 עם הקוד `rest_day` (`RestTimeMiddleware`), ומשימות רקע מתוזמנות ומשימות בתור
לא רצות (`services/jobs.py`). הכל לפי שעון ישראל (`clock.now`).
"""
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from .. import clock
from ..config import settings
from ..models import DayType, InstitutionDay
from . import app_settings

MAX_RUN = 14  # רצף ימי מנוחה ארוך מזה לא קורה; הגנה מלולאה


def enabled(db: Session | None = None) -> bool:
    """כבוי לגמרי בבדיקות (REST_GUARD=0), או כשמזכירת-על כיבתה את `rest.enabled`."""
    return settings.rest_guard and bool(app_settings.get("rest.enabled", db))


def _holidays(db: Session, start: date, end: date) -> set[date]:
    rows = db.query(InstitutionDay.date).filter(InstitutionDay.type == DayType.holiday,
                                                InstitutionDay.date >= start, InstitutionDay.date <= end).all()
    return {r[0] for r in rows}


def is_rest_day(db: Session, d: date, holidays: set[date] | None = None) -> bool:
    if d.weekday() == 5:  # שבת
        return True
    return d in (holidays if holidays is not None else _holidays(db, d, d))


def _times(db: Session) -> tuple[time, time]:
    return (time.fromisoformat(app_settings.get("rest.start_time", db)),
            time.fromisoformat(app_settings.get("rest.end_time", db)))


def reopens_at(db: Session, at: datetime | None = None) -> datetime | None:
    """None כשהמערכת פועלת. אחרת – הרגע שבו היא חוזרת לפעול (סוף רצף השבת והחג)."""
    if not enabled(db):
        return None
    t = at or clock.now()
    d = t.date()
    hol = _holidays(db, d - timedelta(days=1), d + timedelta(days=MAX_RUN))
    start, end = _times(db)
    if is_rest_day(db, d, hol):
        if not is_rest_day(db, d + timedelta(days=1), hol) and t.time() >= end:
            return None  # מוצאי שבת או חג, אחרי השעה
    elif not (is_rest_day(db, d + timedelta(days=1), hol) and t.time() >= start):
        return None  # יום רגיל (או ערב שבת לפני השעה)
    last = d if is_rest_day(db, d, hol) else d + timedelta(days=1)
    for _ in range(MAX_RUN):
        if not is_rest_day(db, last + timedelta(days=1), hol):
            break
        last += timedelta(days=1)
    return datetime.combine(last, end)


def closes_at(db: Session, d: date) -> datetime | None:
    """השעה `rest.start_time` ביום d כשהוא ערב שבת או חג (d עצמו פתוח ולמחרת מנוחה). אחרת None.
    משמש לספירת שעות פתוחות (approvals.deadline_after, החלטה 960)."""
    if not enabled(db):
        return None
    hol = _holidays(db, d, d + timedelta(days=1))
    if is_rest_day(db, d, hol) or not is_rest_day(db, d + timedelta(days=1), hol):
        return None
    return datetime.combine(d, _times(db)[0])


def is_rest_time(db: Session, at: datetime | None = None) -> bool:
    return reopens_at(db, at) is not None


def last_open_day_before(db: Session, d: date) -> date:
    """d עצמו אם הוא לא שבת או חג; אחרת היום האחרון שלפניו (למשל צינתוק שנופל בשבת – יוצא ביום שישי)."""
    hol = _holidays(db, d - timedelta(days=MAX_RUN), d)
    cur = d
    for _ in range(MAX_RUN):
        if not is_rest_day(db, cur, hol):
            return cur
        cur -= timedelta(days=1)
    return cur
