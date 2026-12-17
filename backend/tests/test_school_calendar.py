"""משימה 014: לוח המוסד וימי לימודים (אפיון עסקי §8.3, אפיון טכנולוגי §4.2, §5.1).

הבדיקות של הפונקציות עובדות על שנה עתידית שאין בה נתוני דמו (2031), בתוך session שלא עושה commit,
כך שכל השינויים נעלמים בסוף הבדיקה.
"""
from datetime import date, datetime, timedelta

import pytest

from app import clock
from app.services.school_calendar import SchoolDays, rebuild_school_days, set_period

# שבוע לדוגמה: א' 2 בנובמבר 2031 עד שבת 8 בנובמבר 2031
SUN, MON, TUE, WED, THU, FRI, SAT = (date(2031, 11, d) for d in range(2, 9))
NEXT_SUN = date(2031, 11, 9)


def test_week_days_sanity():
    assert SUN.weekday() == 6 and SAT.weekday() == 5


@pytest.fixture()
def cal(db):
    """לוח של שנת 2031 (השעון "עומד" בתחילת שנת הלימודים תשצ"ב). השינויים לא נשמרים."""
    with clock.frozen(datetime(2031, 9, 1, 8, 0)):
        rebuild_school_days(db)
        yield db
    db.rollback()


def test_ordinal_rises_by_one_per_school_day_and_skips_saturday(cal):
    sd = SchoolDays(cal)
    assert sd.ordinal(MON) == sd.ordinal(SUN) + 1
    assert sd.ordinal(SAT) is None
    assert sd.ordinal(NEXT_SUN) == sd.ordinal(FRI) + 1


# ---------- חגים, חופשות וקצוות ----------

def _holiday(db, start, end=None, name="חג", type_=None):
    from app.models import DayType
    set_period(db, start, end or start, type_ or DayType.holiday, name, actor=None)


def test_holiday_is_not_a_school_day_and_has_no_ordinal(cal):
    _holiday(cal, WED, name="יום עיון")
    sd = SchoolDays(cal)
    assert not sd.is_school_day(WED)
    assert sd.ordinal(WED) is None
    assert sd.ordinal(THU) == sd.ordinal(TUE) + 1


def test_add_skips_saturday(cal):
    sd = SchoolDays(cal)
    assert sd.add(FRI, 1) == NEXT_SUN
    assert sd.add(NEXT_SUN, -1) == FRI
    assert sd.add(SUN, 6) == date(2031, 11, 9)  # א'..ו' = 5 ימים, ה-6 הוא א' הבא


def test_add_skips_holiday_and_vacation_range(cal):
    from app.models import DayType
    _holiday(cal, TUE, name="פורים")
    _holiday(cal, date(2031, 11, 10), date(2031, 11, 20), name="חופשה", type_=DayType.vacation)
    sd = SchoolDays(cal)
    assert sd.add(MON, 1) == WED
    assert sd.add(WED, -1) == MON
    assert sd.add(NEXT_SUN, 1) == date(2031, 11, 21)  # שני עד חמישי בשבוע שאחרי בחופשה
    assert sd.add(date(2031, 11, 21), -1) == NEXT_SUN


def test_add_from_a_day_off(cal):
    """מיום שאינו יום לימודים: יום הלימודים הראשון אחריו הוא +1, האחרון לפניו הוא -1."""
    _holiday(cal, WED)
    sd = SchoolDays(cal)
    assert sd.add(SAT, 1) == NEXT_SUN
    assert sd.add(SAT, -1) == FRI
    assert sd.add(WED, 1) == THU
    assert sd.add(WED, -1) == TUE
    assert sd.add(WED, 0) == WED


def test_between_counts_only_school_days(cal):
    _holiday(cal, WED)
    sd = SchoolDays(cal)
    assert sd.between(SUN, NEXT_SUN) == 5  # א' ב' ג' ה' ו' (בלי רביעי ושבת)
    assert sd.between(NEXT_SUN, SUN) == -5
    assert sd.between(SUN, SUN) == 0
    assert sd.between(SAT, NEXT_SUN) == 0
    assert sd.between(SUN, MON) == 1


def test_n_school_days_before_is_ordinal_minus_n(cal):
    """אפיון טכנולוגי §5.1: "N ימי לימודים לפני d" = ordinal(d) - N."""
    _holiday(cal, WED)
    sd = SchoolDays(cal)
    three_before = sd.add(NEXT_SUN, -3)
    assert three_before == TUE  # ו', ה', (ד' חג) ג'
    assert sd.ordinal(three_before) == sd.ordinal(NEXT_SUN) - 3


def _reference_add(off: set, d: date, n: int) -> date:
    """הגדרה ישירה מהאפיון, בלי טבלה: סופרות ימים שאינם שבת ואינם בלוח."""
    step = 1 if n > 0 else -1
    cur, left = d, abs(n)
    while left:
        cur += timedelta(days=step)
        if cur.weekday() != 5 and cur not in off:
            left -= 1
    return cur


def test_same_results_inside_outside_and_across_the_window(cal):
    """החלון של school_days (תשצ"א–תשצ"ג) לא משנה את התוצאה: גם בקצה שלו וגם מחוצה לו."""
    _holiday(cal, date(2033, 8, 29), date(2033, 9, 3), name="חופשת קיץ", type_=None)
    sd = SchoolDays(cal)
    off = set(sd.off)
    for start in (date(2030, 9, 2), date(2033, 8, 20), date(2033, 8, 31), date(2040, 1, 1), date(2029, 12, 31)):
        for n in (1, 5, 12, -1, -5, -12):
            assert sd.add(start, n) == _reference_add(off, start, n), (start, n)
    a, b = date(2033, 8, 1), date(2033, 10, 1)
    assert sd.between(a, b) == sum(
        1 for i in range((b - a).days) if (a + timedelta(days=i)).weekday() != 5 and a + timedelta(days=i) not in off)


# ---------- המשימה היומית מזיזה את החלון ----------

def test_daily_recompute_moves_the_window_with_the_year(db):
    from app import tasks  # noqa: F401
    from app.services import jobs
    assert jobs.registry()["calendar.recompute"].daily_time is not None
    run = jobs.run_job("calendar.recompute", at=datetime(2031, 9, 1, 7, 0))
    try:
        assert run.status == "ok", run.error
        db.expire_all()
        assert SchoolDays(db).ordinal(SUN) is not None  # שנת תשצ"ב בתוך החלון
    finally:
        jobs.run_job("calendar.recompute")  # החלון חוזר לשנה של היום, לשאר הבדיקות
    db.expire_all()
    assert SchoolDays(db).ordinal(SUN) is None
