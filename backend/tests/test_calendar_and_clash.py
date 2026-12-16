from datetime import date, timedelta

from app.models import Event, EventStatus, EventType, InstitutionDay
from app.services import clash
from app.services.groups import participant_ids
from app.services.school_calendar import SchoolDays


def test_school_days_skip_saturday_and_holidays(db):
    sd = SchoolDays(db)
    sat = date(2026, 12, 19)
    assert sat.weekday() == 5
    assert not sd.is_school_day(sat)
    hol = db.query(InstitutionDay).first()
    assert not sd.is_school_day(hol.date)
    fri = date(2026, 12, 18)
    assert sd.add(fri, 1) > sat


def test_same_day_clash_and_blocked_days(db):
    e = db.query(Event).filter(Event.type == EventType.internal_exam, Event.status == EventStatus.published,
                               Event.blocked_before >= 2).first()
    ids = participant_ids(e)
    found = clash.check(db, date=e.date, student_ids=ids, event_type=EventType.internal_exam)
    assert any(f.kind == "clash" for f in found)
    sd = SchoolDays(db)
    day_before = sd.add(e.date, -1)
    found = clash.check(db, date=day_before, student_ids=ids, event_type=EventType.internal_exam)
    assert any(f.kind == "clash" for f in found), "יום חסום לפני מבחן הוא התנגשות"


def test_no_clash_far_away(db):
    e = db.query(Event).filter(Event.type == EventType.internal_exam).first()
    far = SchoolDays(db).next_school_day(date.today() + timedelta(days=300))
    found = clash.check(db, date=far, student_ids=participant_ids(e), event_type=EventType.internal_exam)
    assert not [f for f in found if f.kind == "clash"]


def test_load_level_thresholds():
    assert clash.load_level(0, 10) == 0
    assert clash.load_level(2, 10) == 1
    assert clash.load_level(10, 10) == 2
    assert clash.load_level(30, 10) == 3
