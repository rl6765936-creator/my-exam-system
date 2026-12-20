"""U3 (#186): משך משוער, שני מבחנים ביום, מבחן לחלק מהכיתה ומקסימום ימי הקדמה.

הצעת אפיון 18.12 §2 ("מה רושמים על כל מבחן"), §6.1 · החלטות 610–616.
"""
from datetime import time, timedelta

import pytest
from sqlalchemy.orm import object_session

from app.clock import today
from app.models import Event, EventType
from app.services import clash
from app.services import events as svc
from app.services.clash import ProposedEvent, hours_overlap
from app.services.school_calendar import SchoolDays
from tests.test_clash_engine import _event, _home_class, _ids, _quiet_sunday, _students
from tests.test_event_form import _body, _create, _saved


@pytest.fixture()
def tx(db):
    yield db
    db.rollback()


@pytest.fixture()
def sun(tx):
    return _quiet_sunday(SchoolDays(tx))


def _timed(e: Event, at: time, minutes: int | None) -> Event:
    e.time, e.duration_minutes = at, minutes
    object_session(e).flush()  # הסשן בלי autoflush: המנוע קורא את האירועים הקיימים מהמסד
    return e


# ---------------- חפיפת שעות (פונקציה טהורה) ----------------

@pytest.mark.parametrize("a, da, b, db_, overlap", [
    (time(8, 0), 120, time(10, 0), 90, False),   # קודש בבוקר ותכנות מ-10:00
    (time(8, 0), 121, time(10, 0), 90, True),    # דקה אחת חופפת
    (time(10, 0), 90, time(8, 0), 120, False),   # הסדר לא משנה
    (time(9, 0), 60, time(9, 30), 60, True),
    (time(9, 0), None, time(14, 0), 60, True),   # בלי משך לאחד מהם – נחשב חופף
    (None, 60, time(14, 0), 60, True),
])
def test_hours_overlap(a, da, b, db_, overlap):
    assert hours_overlap(a, da, b, db_) is overlap


# ---------------- המנוע: שני מבחנים באותו יום ----------------

def test_two_exams_same_day_without_overlap_is_only_a_warning(tx, sun):
    home = _home_class(tx)
    sts = _students(tx, 3, home)
    _timed(_event(tx, sun, group=home, owner="bracha"), time(8, 0), 120)
    p = ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam, time=time(10, 0),
                      duration_minutes=90)
    [f] = clash.check(tx, p)
    assert (f.kind, f.subkind) == ("load", "same_day_ok")
    assert not f.requires_approval and f.approver_id is None
    assert not clash.has_clash([f])


def test_two_exams_same_day_with_overlapping_hours_is_a_clash(tx, sun):
    home = _home_class(tx)
    sts = _students(tx, 2, home)
    _timed(_event(tx, sun, group=home, owner="bracha"), time(8, 0), 150)
    p = ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam, time=time(10, 0),
                      duration_minutes=90)
    [f] = clash.check(tx, p)
    assert (f.kind, f.subkind) == ("clash", "same_day")


def test_exam_without_duration_still_clashes_on_the_same_day(tx, sun):
    home = _home_class(tx)
    sts = _students(tx, 2, home)
    _timed(_event(tx, sun, group=home, owner="bracha"), time(8, 0), None)
    p = ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam, time=time(13, 0),
                      duration_minutes=60)
    assert [f.subkind for f in clash.check(tx, p)] == ["same_day"]


def test_from_event_carries_hours_and_dry_path_agrees(tx, sun):
    home = _home_class(tx)
    sts = _students(tx, 2, home)
    _timed(_event(tx, sun, group=home, owner="bracha"), time(8, 0), 120)
    mine = _timed(_event(tx, sun + timedelta(days=1), group=home), time(10, 0), 90)
    p = ProposedEvent.from_event(mine, on_date=sun)
    assert (p.time, p.duration_minutes) == (time(10, 0), 90)
    assert [f.subkind for f in clash.check(tx, p)] == ["same_day_ok"]
    # הלוח הצבוע (המסלול ה"יבש") מסמן את אותו יום כעומס ולא כהתנגשות
    exp = clash.expected_by_day(tx, [sun], student_ids=_ids(sts), event_type=EventType.internal_exam,
                                exclude_event_ids={mine.id}, time=time(10, 0), duration_minutes=90)
    assert exp[sun] == "load"
    exp = clash.expected_by_day(tx, [sun], student_ids=_ids(sts), event_type=EventType.internal_exam,
                                exclude_event_ids={mine.id})
    assert exp[sun] == "clash"


# ---------------- הטופס: מקסימום ימי הקדמה ומבחן לחלק מהכיתה ----------------

def _d(db, offset):
    return SchoolDays(db).next_school_day(today() + timedelta(days=offset))


def test_max_advance_days_and_partial_class_are_saved(client, as_, db):
    r = _create(client, as_, _body(db, "internal_exam", _d(db, 241), max_advance_days=3, partial_class=True))
    e = _saved(db, r)
    assert (e.allow_advance, e.max_advance_days, e.partial_class) == (True, 3, True)
    out = r.json()["event"]
    assert out["max_advance_days"] == 3 and out["partial_class"] is True


def test_max_advance_days_cleared_without_allow_advance(client, as_, db):
    e = _saved(db, _create(client, as_, _body(db, "internal_exam", _d(db, 243), allow_advance=False,
                                              max_advance_days=3)))
    assert e.max_advance_days is None


def test_max_advance_days_below_one_is_rejected(client, as_, db):
    r = _create(client, as_, _body(db, "internal_exam", _d(db, 245), max_advance_days=0))
    assert r.status_code == 400


def test_external_exam_has_no_advance_limit(client, as_, db):
    e = _saved(db, _create(client, as_, _body(db, "external_exam", _d(db, 247), max_advance_days=4)))
    assert (e.allow_advance, e.max_advance_days) == (False, None)


@pytest.mark.parametrize("type_, kept", [("internal_exam", True), ("external_exam", True), ("trip", False),
                                         ("submission", False)])
def test_partial_class_only_for_exams(client, as_, db, type_, kept):
    e = _saved(db, _create(client, as_, _body(db, type_, _d(db, 249), partial_class=True)))
    assert e.partial_class is kept


# ---------------- אכיפה בשרת: הקדמה ----------------

def test_advance_limit_enforced_in_school_days(tx, sun):
    home = _home_class(tx)
    _students(tx, 1, home)
    e = _event(tx, sun, group=home)
    e.postponable, e.allow_advance, e.max_advance_days = True, True, 2
    sd = SchoolDays(tx)
    assert svc.date_rules_error(tx, e, sd.add(sun, -2)) is None
    err = svc.date_rules_error(tx, e, sd.add(sun, -3))
    assert err and "ימי ההקדמה" in err
    e.max_advance_days = None  # בלי הגבלה
    assert svc.date_rules_error(tx, e, sd.add(sun, -3)) is None
    e.allow_advance = False
    assert svc.date_rules_error(tx, e, sd.add(sun, -1)) == "לא מותר להקדים את המבחן"


# ---------------- תיקון שעה אחרי הפרסום ----------------

def test_changing_hours_after_publish_into_an_overlap_is_rejected(client, as_, db):
    d = _d(db, 251)
    first = _create(client, as_, _body(db, "internal_exam", d, draft=False, time="08:00", duration_minutes=120,
                                       blocked_before=0, blocked_after=0, title="U3 בוקר"))
    assert first.json()["status"] == "published", first.text
    body = _body(db, "internal_exam", d, draft=False, time="10:00", duration_minutes=90, blocked_before=0,
                 blocked_after=0, title="U3 צהריים")
    r = _create(client, as_, body)
    # שני מבחנים באותו יום בשעות שלא חופפות: אזהרת עומס בלבד, ונשמר אחרי אישור העומס
    assert r.json()["saved"] is False and r.json()["has_clash"] is False and r.json()["load_only"] is True
    r = _create(client, as_, {**body, "confirm_load": True})
    assert r.json()["status"] == "published", r.text
    eid = r.json()["event"]["id"]
    h = as_("miriam")
    r = client.patch(f"/api/events/{eid}/details", headers=h, json={"time": "09:00"})
    assert r.status_code == 400 and "חופף" in r.json()["message_he"]
    db.expire_all()
    assert db.get(Event, eid).time == time(10, 0)
    # שעה מאוחרת יותר – עדיין לא חופפת, ונשמרת
    assert client.patch(f"/api/events/{eid}/details", headers=h, json={"time": "11:00"}).status_code == 200
