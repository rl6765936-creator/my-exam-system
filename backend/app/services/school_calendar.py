"""לוח המוסד וחישוב ימי לימודים (משימה 014). ימי לימודים = בלי שבתות, חגים וחופשות."""
from datetime import date, timedelta

from sqlalchemy.orm import Session

from ..config import settings
from ..models import InstitutionDay


def off_days(db: Session) -> dict[date, InstitutionDay]:
    return {d.date: d for d in db.query(InstitutionDay).all()}


class SchoolDays:
    """מחשבון ימי לימודים עם מטמון של ימי החופש (טוענים פעם אחת לכל בקשה)."""

    def __init__(self, db: Session):
        self.off = off_days(db)

    def is_school_day(self, d: date) -> bool:
        return d.weekday() != 5 and d not in self.off  # 5 = שבת

    def add(self, d: date, n: int) -> date:
        step = 1 if n >= 0 else -1
        left = abs(n)
        cur = d
        while left > 0:
            cur += timedelta(days=step)
            if self.is_school_day(cur):
                left -= 1
        return cur

    def between(self, a: date, b: date) -> int:
        """מספר ימי הלימודים בטווח [a, b) (כולל a, לא כולל b). אם a > b מחזיר מספר שלילי."""
        if a == b:
            return 0
        sign = 1
        if a > b:
            a, b, sign = b, a, -1
        cnt = 0
        cur = a
        while cur < b:
            if self.is_school_day(cur):
                cnt += 1
            cur += timedelta(days=1)
        return sign * cnt

    def next_school_day(self, d: date) -> date:
        cur = d
        while not self.is_school_day(cur):
            cur += timedelta(days=1)
        return cur


def is_school_day(db: Session, d: date) -> bool:
    return SchoolDays(db).is_school_day(d)


def add_school_days(db: Session, d: date, n: int) -> date:
    return SchoolDays(db).add(d, n)


def school_days_between(db: Session, a: date, b: date) -> int:
    return SchoolDays(db).between(a, b)


def school_year_bounds(today: date) -> tuple[date, date]:
    m = settings.school_year_start_month
    start_year = today.year if today.month >= m else today.year - 1
    return date(start_year, m, 1), date(start_year + 1, m, 1) - timedelta(days=1)
