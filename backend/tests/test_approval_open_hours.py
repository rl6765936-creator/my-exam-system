"""זמן התגובה לבקשת אישור נספר רק בשעות שבהן המערכת פתוחה (FIX18, #250, החלטה 960).

ביום שלפני שבת או חג סופרים עד `rest.start_time` (13:00), ובמוצאי שבת או חג מ-`rest.end_time` (21:00).
שבת וחג עצמם לא נספרים. רגילה 48 שעות, דחופה 12 (ברירות המחדל בהגדרות).

בדיקות החישוב: 2031-05-08 יום חמישי, 2031-05-09 שישי, 2031-05-10 שבת, 2031-05-11 ראשון (כמו test_rest_days).
"""
from datetime import date, datetime, time, timedelta

import pytest

from app import clock
from app.clock import today
from app.config import settings
from app.models import ApprovalRequest, DayType, InstitutionDay, Notification, RequestStatus, User
from app.services import approvals, super_role
from app.services.school_calendar import SchoolDays

from tests.test_approvals import _request, no_availability  # noqa: F401  (פיקסצ'ר משותף)

THU, FRI, SAT, SUN = date(2031, 5, 8), date(2031, 5, 9), date(2031, 5, 10), date(2031, 5, 11)
MON, TUE, WED = date(2031, 5, 12), date(2031, 5, 13), date(2031, 5, 14)
URGENT, NORMAL = 12, 48


@pytest.fixture(autouse=True)
def guard_on(monkeypatch):
    monkeypatch.setattr(settings, "rest_guard", True)


def at(d: date, h: int, m: int = 0) -> datetime:
    return datetime.combine(d, time(h, m))


def holiday(db, *days: date) -> None:
    """חג בלוח המוסד, בלי commit (נעלם כשהבדיקה נגמרת)."""
    for d in days:
        db.add(InstitutionDay(date=d, type=DayType.holiday, name="חג לבדיקה"))
    db.flush()


def test_urgent_on_friday_morning_counts_only_until_closing(db):
    """הדוגמה מהמשימה: דחופה בשישי 09:00. היה: שישי 21:00 (4 שעות פתוחות בלבד).
    עכשיו: 4 בשישי (עד 13:00), 3 במוצאי שבת (21:00–24:00), 5 בראשון."""
    assert approvals.deadline_after(db, at(FRI, 9), URGENT) == at(SUN, 5)
    # התזכורת (חצי הזמן): 4 בשישי ועוד 2 במוצאי שבת – לפני הפקיעה ובזמן שהמערכת פתוחה
    assert approvals.deadline_after(db, at(FRI, 9), URGENT / 2) == at(SAT, 23)


def test_normal_on_thursday_does_not_lose_friday_afternoon(db):
    """רגילה בחמישי 10:00: 14 בחמישי, 13 בשישי, 3 במוצאי שבת, 18 בראשון. היה: ראשון 10:00 (8 שעות פחות)."""
    assert approvals.deadline_after(db, at(THU, 10), NORMAL) == at(SUN, 18)


def test_holiday_eve(db):
    """חג ביום שני: בערב החג (ראשון) עד 13:00, והחג עצמו נספר רק מ-21:00."""
    holiday(db, MON)
    assert approvals.deadline_after(db, at(SUN, 9), URGENT) == at(TUE, 5)


def test_two_day_holiday(db):
    """חג של יומיים (שלישי ורביעי) הוא רצף אחד: אין שעות פתוחות ביום הראשון שלו."""
    holiday(db, TUE, WED)
    assert approvals.deadline_after(db, at(MON, 9), URGENT) == at(THU + timedelta(days=7), 5)


@pytest.mark.parametrize("created", [at(FRI, 14), at(SAT, 10)])
def test_request_created_during_rest_time_starts_at_reopening(db, created):
    """בקשה שנוצרת בזמן מנוחה מתחילה להיספר בשעת הפתיחה: 3 במוצאי שבת ועוד 9 בראשון."""
    assert approvals.deadline_after(db, created, URGENT) == at(SUN, 9)


def test_deadline_that_ends_at_closing_moves_to_reopening(db):
    """יעד שנגמר בדיוק בשעת הסגירה לא נשאר בזמן מנוחה (tick לא רץ אז) – הוא עובר לשעת הפתיחה."""
    assert approvals.deadline_after(db, at(FRI, 9), 4) == at(SAT, 21)


def test_midweek_request_is_unchanged(db, monkeypatch):
    """באמצע השבוע אין שינוי: 48 שעות שעון, בדיוק כמו בלי שבת וחג."""
    assert approvals.deadline_after(db, at(SUN, 9), NORMAL) == at(TUE, 9)
    assert approvals.deadline_after(db, at(MON, 8), URGENT) == at(MON, 20)
    monkeypatch.setattr(settings, "rest_guard", False)
    assert approvals.deadline_after(db, at(SUN, 9), NORMAL) == at(TUE, 9)


def test_super_role_answer_late_uses_open_hours(db):
    """אותו חישוב גם ב-super_role.answer_late: רגילה מיום שישי 09:00 פוקעת בשני 17:00 (ולא בשני 09:00)."""
    with clock.frozen(at(MON, 12)):
        assert not super_role.answer_late(db, at(FRI, 9))
    with clock.frozen(at(MON, 17)):
        assert super_role.answer_late(db, at(FRI, 9))


def _free_friday(db) -> date:
    """יום שישי עתידי שבו חמישי ושישי ימי לימודים, השבת אינה חג, ויום ראשון יום לימודים."""
    sd = SchoolDays(db)
    d = today() + timedelta(days=30)
    while True:
        d += timedelta(days=1)
        if d.weekday() == 4 and sd.is_school_day(d) and sd.is_school_day(d - timedelta(days=1)) \
                and d + timedelta(days=1) not in sd.off and sd.is_school_day(d + timedelta(days=2)):
            return d


def test_tick_reminds_before_expiry_across_shabbat(client, as_, db, no_availability):  # noqa: F811
    """דחופה בשישי 09:00: במוצאי שבת היא לא פוקעת מיד – קודם יוצאת תזכורת, ורק אחריה הפקיעה."""
    fri = _free_friday(db)
    sat, sun = fri + timedelta(days=1), fri + timedelta(days=2)
    with clock.frozen(at(fri, 9)):
        # יום מבחן רחוק משלו, שלא יתנגש בימים של test_approvals (450 + 2k) ושל בדיקות אחרות
        req, _ = _request(client, as_, db, SchoolDays(db).add(today(), 1777), urgent=True)
    assert req.due_at == at(sun, 5) and req.reminder_at == at(sat, 23)
    miriam = db.query(User).filter_by(username="miriam").one()

    def state():
        db.expire_all()
        r = db.get(ApprovalRequest, req.id)
        sent = db.query(Notification).filter_by(user_id=miriam.id, kind="approval_reminder", ref_id=req.id).count()
        return r.status, sent

    with clock.frozen(at(sat, 21, 5)):  # מוצאי שבת: עוד לא חצי הזמן, ובוודאי לא פקעה
        approvals.tick(db)
        db.commit()
    assert state() == (RequestStatus.pending, 0)
    with clock.frozen(at(sat, 23, 5)):
        approvals.tick(db)
        db.commit()
    assert state() == (RequestStatus.pending, 1)
    with clock.frozen(at(sun, 5, 5)):
        approvals.tick(db)
        db.commit()
    assert state() == (RequestStatus.expired, 1)
