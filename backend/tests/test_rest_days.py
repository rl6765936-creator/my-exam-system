"""שבת וחג: המערכת לא פועלת (services/rest_days, rest_guard, החלטה 900).

2031-05-09 יום שישי, 2031-05-10 שבת, 2031-05-11 יום ראשון. ברירות המחדל: סגירה ב-13:00, פתיחה ב-21:00.
"""
import uuid
from datetime import date, datetime, time

import pytest

from app import clock
from app.config import settings
from app.models import DayType, InstitutionDay
from app.services import app_settings, jobs, rest_days
from app.services.makeup import call_send_date
from app.models import CallPref

THU, FRI, SAT, SUN, MON = date(2031, 5, 8), date(2031, 5, 9), date(2031, 5, 10), date(2031, 5, 11), date(2031, 5, 12)


@pytest.fixture(autouse=True)
def guard_on(monkeypatch):
    monkeypatch.setattr(settings, "rest_guard", True)


def at(d: date, h: int, m: int = 0) -> datetime:
    return datetime.combine(d, time(h, m))


def holiday(db, d: date, kind: DayType = DayType.holiday) -> None:
    db.add(InstitutionDay(date=d, type=kind, name="חג לבדיקה"))
    db.flush()


@pytest.mark.parametrize("when, closed", [
    (at(FRI, 12, 59), False),   # ערב שבת לפני השעה
    (at(FRI, 13, 0), True),     # מהשעה בערב שבת
    (at(SAT, 10, 0), True),
    (at(SAT, 20, 59), True),
    (at(SAT, 21, 0), False),    # מוצאי שבת
    (at(SUN, 9, 0), False),
])
def test_shabbat_times(db, when, closed):
    assert rest_days.is_rest_time(db, when) is closed


def test_reopens_at_end_of_shabbat(db):
    assert rest_days.reopens_at(db, at(FRI, 15, 0)) == at(SAT, 21, 0)
    assert rest_days.reopens_at(db, at(SUN, 9, 0)) is None


def test_holiday_from_institution_calendar(db):
    holiday(db, MON)
    assert rest_days.is_rest_time(db, at(SUN, 14, 0))  # ערב חג
    assert rest_days.reopens_at(db, at(SUN, 14, 0)) == at(MON, 21, 0)
    assert not rest_days.is_rest_time(db, at(MON, 21, 30))


def test_holiday_right_after_shabbat_is_one_run(db):
    holiday(db, SUN)
    assert rest_days.is_rest_time(db, at(SAT, 22, 0))  # מוצאי שבת, אבל מחר חג
    assert rest_days.reopens_at(db, at(FRI, 14, 0)) == at(SUN, 21, 0)


def test_vacation_is_not_rest(db):
    holiday(db, MON, DayType.vacation)
    assert not rest_days.is_rest_time(db, at(MON, 10, 0))
    assert not rest_days.is_rest_time(db, at(SUN, 14, 0))


def test_disabled_by_setting(db, monkeypatch):
    real = app_settings.get
    monkeypatch.setattr(app_settings, "get", lambda k, db=None: False if k == "rest.enabled" else real(k, db))
    assert not rest_days.is_rest_time(db, at(SAT, 10, 0))


def test_api_closed_on_shabbat(client):
    with clock.frozen(at(SAT, 10, 0)):
        r = client.get("/api/me")
    assert r.status_code == 503
    body = r.json()
    assert body["code"] == "rest_day"
    assert body["details"]["reopens_at"] == at(SAT, 21, 0).isoformat()
    assert "שבת" in body["message_he"]
    # תאריך עברי, ואחריו הלועזי בסוגריים (FIX80)
    from app.services.util import greg_date, heb_date
    assert f"{heb_date(SAT)} בשעה 21:00 ({greg_date(SAT)})" in body["message_he"]


def test_health_not_blocked_and_weekday_open(client):
    with clock.frozen(at(SAT, 10, 0)):
        assert client.get("/health").status_code == 200
    with clock.frozen(at(SUN, 10, 0)):
        assert client.get("/api/me").status_code == 401  # פתוח: בלי התחברות מקבלים 401 ולא 503


@pytest.fixture()
def reg(monkeypatch):
    monkeypatch.setattr(jobs, "_registry", {})
    tag = uuid.uuid4().hex[:8]

    @jobs.job(f"r{tag}.daily", daily_at=time(7, 0))
    def daily(db):
        return {"ran": True}

    @jobs.job(f"r{tag}.echo")
    def echo(db):
        return {"ran": True}

    return {"daily": f"r{tag}.daily", "echo": f"r{tag}.echo"}


def test_scheduled_job_skipped_on_shabbat_and_runs_after(reg):
    run = jobs.run_job(reg["daily"], trigger="schedule", at=at(SAT, 7, 0))
    assert run.status == "skipped" and run.result == {"reason": "rest_day"}
    assert jobs.run_job(reg["daily"], trigger="catch_up", at=at(SAT, 21, 30)).status == "ok"


def test_manual_run_not_blocked(reg):
    assert jobs.run_job(reg["daily"], trigger="manual", at=at(SAT, 7, 0)).status == "ok"


def test_queue_waits_until_after_shabbat(reg, db):
    queued = jobs.enqueue(db, reg["echo"])
    db.commit()
    assert all(r.id != queued.id for r in jobs.run_queued(at=at(SAT, 10, 0)))
    assert any(r.id == queued.id and r.status == "ok" for r in jobs.run_queued(at=at(SUN, 8, 0)))


@pytest.mark.parametrize("slot, pref, expected", [
    # FIX17 (#249, החלטה 930): יום שישי ב-17:00 (voice.send_time) כבר אחרי הסגירה (13:00) → יום חמישי
    (SUN, CallPref.one_day, THU),
    (MON, CallPref.two_days, THU),
    (MON, CallPref.one_day, SUN),
    (SUN, CallPref.morning, SUN),       # בבוקר המבחן – אחרי מוצאי שבת, לא זז
])
def test_call_never_on_shabbat(db, slot, pref, expected):
    assert call_send_date(db, slot, pref) == (expected, pref == CallPref.morning)


def test_call_before_holiday_moves_back(db):
    """חג ביום שני: ערב החג (ראשון) ב-17:00 סגור, ויום שישי לפניו גם – הצינתוק יוצא ביום חמישי."""
    holiday(db, MON)
    assert call_send_date(db, date(2031, 5, 13), CallPref.one_day) == (THU, False)


def test_call_on_holiday_eve_moves_to_the_open_day_before(db):
    """חג ביום חמישי: מועד ביום שישי שאחריו – ערב החג (רביעי) סגור ב-17:00, הצינתוק ביום שלישי."""
    holiday(db, THU)
    assert call_send_date(db, FRI, CallPref.one_day) == (date(2031, 5, 6), False)


def test_call_send_day_follows_the_send_time_setting(db, monkeypatch):
    """שעת שליחה לפני הסגירה (למשל 12:00): יום שישי פתוח, הצינתוק נשאר בו."""
    from app.services import voice_calls
    real = app_settings.get
    monkeypatch.setattr(voice_calls.app_settings, "get",
                        lambda key, db=None: "12:00" if key == "voice.send_time" else real(key, db))
    assert call_send_date(db, SUN, CallPref.one_day) == (FRI, False)


def test_call_on_friday_when_rest_guard_is_off(db, monkeypatch):
    monkeypatch.setattr(settings, "rest_guard", False)
    assert call_send_date(db, SUN, CallPref.one_day) == (FRI, False)
