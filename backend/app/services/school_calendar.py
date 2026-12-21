"""לוח המוסד וחישוב ימי לימודים (משימה 014, אפיון טכנולוגי §4.2, §5.1).

יום לימודים = כל יום חוץ משבת ומהימים בטבלה `institution_days` (חגים וחופשות).

שימוש מכל מודול (הרכיב המשותף "לוח המוסד וימי לימודים"):

    sd = SchoolDays(db)          # טוען את הלוח פעם אחת; לשימוש חוזר בתוך אותה בקשה
    sd.is_school_day(d)          # האם d יום לימודים
    sd.add(d, n)                 # n ימי לימודים אחרי d (n שלילי – לפני). n=0 מחזיר את d
    sd.between(a, b)             # מספר ימי הלימודים ב-[a, b); שלילי אם a > b
    sd.next_school_day(d)        # d אם הוא יום לימודים, אחרת יום הלימודים הבא
    sd.ordinal(d)                # המספר הסידורי של יום הלימודים d בטבלה school_days (או None)

`school_days` היא טבלה מחושבת עם ordinal עולה לכל יום לימודים, בחלון שמכסה את שנת הלימודים
הקודמת, הנוכחית והבאה, ואת כל הימים שבלוח. היא נבנית מחדש (`rebuild_school_days`) בכל שינוי בלוח
ופעם ביום (המשימה `calendar.recompute`), כדי שהחלון יזוז עם השנה. בתוך החלון "N ימי לימודים לפני d"
הוא חיסור של ordinal; מחוץ לו החישוב נעשה בספירה יום-יום, עם אותה תוצאה.

שינוי בלוח עושים רק דרך `set_period` / `replace_period` / `remove_period` / `remove_day`: הן רושמות
היסטוריה, בונות מחדש את school_days ושולחות `InstitutionCalendarChanged`. בלי commit בתוכן.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, timedelta

from sqlalchemy import delete, insert, select, text
from sqlalchemy.orm import Session

from ..clock import today
from ..config import settings
from ..models import DayType, InstitutionDay, SchoolDay, User
from ..security import bad
from . import bus
from .history import record

SATURDAY = 5


def off_days(db: Session) -> dict[date, InstitutionDay]:
    return {d.date: d for d in db.query(InstitutionDay).all()}


def school_year_bounds(day: date) -> tuple[date, date]:
    m = settings.school_year_start_month
    start_year = day.year if day.month >= m else day.year - 1
    return date(start_year, m, 1), date(start_year + 1, m, 1) - timedelta(days=1)


def _shift_year(d: date, years: int) -> date:
    return d.replace(year=d.year + years)


def calendar_window(db: Session, ref: date | None = None) -> tuple[date, date]:
    """החלון של school_days: משנת הלימודים הקודמת עד הבאה, ומורחב כך שיכלול כל יום שבלוח."""
    ref = ref or today()
    start, end = school_year_bounds(ref)
    start, end = _shift_year(start, -1), _shift_year(end + timedelta(days=1), 1) - timedelta(days=1)
    lo, hi = db.execute(select(InstitutionDay.date).order_by(InstitutionDay.date).limit(1)).scalar(), \
        db.execute(select(InstitutionDay.date).order_by(InstitutionDay.date.desc()).limit(1)).scalar()
    if lo is not None and lo < start:
        start = school_year_bounds(lo)[0]
    if hi is not None and hi > end:
        end = school_year_bounds(hi)[1]
    return start, end


def rebuild_school_days(db: Session, ref: date | None = None) -> int:
    """בונה מחדש את school_days בחלון הלוח. מחזירה את מספר ימי הלימודים. בלי commit.

    נעילת advisory עד סוף הטרנזקציה: שתי בניות במקביל (שינוי בלוח ו-calendar.recompute) רצות
    אחת אחרי השנייה, ולא נכשלות על school_days.date (FIX26, החלטה 995).
    """
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('school_days'))"))
    start, end = calendar_window(db, ref)
    off = set(db.execute(select(InstitutionDay.date).where(InstitutionDay.date.between(start, end))).scalars())
    rows = []
    cur = start
    while cur <= end:
        if cur.weekday() != SATURDAY and cur not in off:
            rows.append({"date": cur, "ordinal": len(rows) + 1})
        cur += timedelta(days=1)
    db.execute(delete(SchoolDay))
    if rows:
        db.execute(insert(SchoolDay), rows)
    return len(rows)


class SchoolDays:
    """מחשבון ימי לימודים. טוען את הלוח ואת school_days פעם אחת (מומלץ אחד לכל בקשה)."""

    def __init__(self, db: Session):
        self.off = off_days(db)
        rows = db.execute(select(SchoolDay.date, SchoolDay.ordinal).order_by(SchoolDay.ordinal)).all()
        self._dates: list[date] = [r.date for r in rows]
        self._ordinal: dict[date, int] = {r.date: r.ordinal for r in rows}

    def is_school_day(self, d: date) -> bool:
        return d.weekday() != SATURDAY and d not in self.off

    def ordinal(self, d: date) -> int | None:
        return self._ordinal.get(d)

    def _in_window(self, d: date) -> bool:
        return bool(self._dates) and self._dates[0] <= d <= self._dates[-1]

    def add(self, d: date, n: int) -> date:
        if n == 0:
            return d
        if self._in_window(d):
            # מספר ימי הלימודים בחלון עד d (כולל d כשמתקדמים, לא כולל כשחוזרים אחורה)
            idx = bisect_right(self._dates, d) - 1 + n if n > 0 else bisect_left(self._dates, d) + n
            if 0 <= idx < len(self._dates):
                return self._dates[idx]
        return self._add_by_counting(d, n)

    def _add_by_counting(self, d: date, n: int) -> date:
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
        if self._in_window(a) and self._in_window(b):
            return bisect_left(self._dates, b) - bisect_left(self._dates, a)
        return self._between_by_counting(a, b)

    def _between_by_counting(self, a: date, b: date) -> int:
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


# ---------------- שינויים בלוח (המזכירות) ----------------

MAX_PERIOD_DAYS = 366


def _days(start: date, end: date) -> list[date]:
    if end < start:
        bad("טווח תאריכים לא תקין: תאריך הסיום לפני תאריך ההתחלה")
    if (end - start).days + 1 > MAX_PERIOD_DAYS:
        bad(f"אפשר להזין עד {MAX_PERIOD_DAYS} ימים בפעם אחת")
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _rows(db: Session, dates: list[date]) -> list[InstitutionDay]:
    if not dates:
        return []
    return db.query(InstitutionDay).filter(InstitutionDay.date.in_(dates)).order_by(InstitutionDay.date).all()


def _describe(rows: list[InstitutionDay]) -> list[dict]:
    return [{"date": r.date, "type": r.type, "name": r.name} for r in rows]


def _change(db: Session, actor: User | None, action: str, *, remove: list[date],
            add: list[date], type_: DayType | None = None, name: str | None = None,
            auto_move: bool = True) -> list[date]:
    """השינוי עצמו: מסירה את remove, מוסיפה (או מעדכנת) את add, ורושמת, בונה מחדש ושולחת אירוע."""
    if add:
        name = (name or "").strip()
        if not name:
            bad("חובה לתת שם לחג או לחופשה")
        if type_ is None:
            bad("חובה לבחור סוג: חג או חופשה")
    dates = sorted(set(remove) | set(add))
    old_rows = _rows(db, dates)
    old = _describe(old_rows)
    by_date = {r.date: r for r in old_rows}
    for d in set(remove) - set(add):
        if d in by_date:
            db.delete(by_date.pop(d))
    for d in add:
        if d in by_date:
            by_date[d].type, by_date[d].name = type_, name  # type: ignore[assignment]
        else:
            db.add(InstitutionDay(date=d, type=type_, name=name))
    db.flush()
    rebuild_school_days(db)
    new = {"start": min(add), "end": max(add), "type": type_, "name": name} if add else None
    record(db, "calendar", 0, action, actor=actor, old={"days": old} if old else None, new=new)
    bus.publish(db, bus.InstitutionCalendarChanged(
        dates=dates, added_off=[(d, name or "") for d in add], actor=actor,
        was_off=[r.date for r in old_rows], auto_move=auto_move))
    return dates


def set_period(db: Session, start: date, end: date, type_: DayType, name: str, actor: User | None,
               *, auto_move: bool = True, action: str = "הוספת ימים ללוח המוסד") -> list[date]:
    """מוסיפה חג או חופשה בטווח [start, end]. יום שכבר בלוח מקבל את הסוג והשם החדשים.
    auto_move=False: מבחן פנימי שנופל על הימים רק מסומן לטיפול ולא זז (ייבוא מאקסל, החלטה 1661)."""
    days = _days(start, end)
    return _change(db, actor, action, remove=[], add=days, type_=type_, name=name, auto_move=auto_move)


def replace_period(db: Session, old_start: date, old_end: date, start: date, end: date,
                   type_: DayType, name: str, actor: User | None) -> list[date]:
    """עריכת תקופה: הימים של [old_start, old_end] יוצאים מהלוח, ו-[start, end] נכנסים עם הסוג והשם."""
    return _change(db, actor, "עריכת תקופה בלוח המוסד", remove=_days(old_start, old_end),
                   add=_days(start, end), type_=type_, name=name)


def remove_period(db: Session, start: date, end: date, actor: User | None) -> list[date]:
    """מסירה מהלוח את כל הימים בטווח [start, end] (הם חוזרים להיות ימי לימודים, חוץ משבת)."""
    return _change(db, actor, "הסרת ימים מלוח המוסד", remove=_days(start, end), add=[])


def remove_day(db: Session, day: InstitutionDay, actor: User | None) -> list[date]:
    return _change(db, actor, "הסרת יום מלוח המוסד", remove=[day.date], add=[])
