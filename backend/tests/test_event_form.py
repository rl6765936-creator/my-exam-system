"""משימה 059: טופס אירוע מלא לכל הסוגים.

עסקי §9.1 (שדות הטופס לפי סוג), §5.1.3 (קבוע / גמיש, מבחן חיצוני) · טכנולוגי §4.3 (CHECK על מבחן חיצוני),
§5.1 (אירוע רק ביום לימודים) · החלטות 180–186.
"""
from datetime import time, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app.clock import today
from app.models import Event, EventType, Setting, Specialization, Subject, User
from app.services import app_settings
from app.services.school_calendar import SchoolDays

ALL_TYPES = [t.value for t in EventType]
EXEMPT_KEY = "events.non_school_day_types"


@pytest.fixture()
def restore_exempt(db):
    yield
    db.rollback()
    row = db.get(Setting, EXEMPT_KEY)
    row.value, row.updated_by_id, row.updated_at = app_settings.REGISTRY[EXEMPT_KEY].default, None, None
    db.commit()
    app_settings.invalidate()


def _day(db, offset: int):
    return SchoolDays(db).next_school_day(today() + timedelta(days=offset))


def _saturday(db, offset: int = 260):
    d = today() + timedelta(days=offset)
    while d.weekday() != 5:
        d += timedelta(days=1)
    assert not SchoolDays(db).is_school_day(d)
    return d


def _body(db, type_: str, d, **kw) -> dict:
    """אירוע של מרים (התמחות חינוך מיוחד) עם כל השדות של הטופס."""
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    spec = db.query(Specialization).filter_by(name="חינוך מיוחד").one()
    body = {
        "type": type_, "title": f"059 – {type_}", "subject_id": subj.id, "group_type": "specialization",
        "group_id": spec.id, "date": d.isoformat(), "time": "10:00", "prep_start": (d - timedelta(days=14)).isoformat(),
        "duration_minutes": 90, "teacher_name": "המורה רחל", "description": "תיאור לתלמידות",
        "internal_notes": "הערה פנימית", "fixed": False, "blocked_before": 2, "blocked_after": 1,
        "postponable": True, "max_postpone_days": 5, "allow_advance": True, "draft": True,
    }
    body.update(kw)
    return body


def _create(client, as_, body, who="miriam"):
    return client.post("/api/events", headers=as_(who), json=body)


def _saved(db, r) -> Event:
    assert r.status_code == 200, r.text
    assert r.json()["saved"] is True
    db.expire_all()
    return db.get(Event, r.json()["event"]["id"])


# ---------------- כל סוג שומר רק את השדות שלו (עסקי §9.1) ----------------

# מה נשמר מכל שדה שנשלח, לפי סוג. מקור: הטבלה בעסקי §9.1 והחלטה 181.
EXPECTED = {
    #                  prep_start, blocked(2,1), postpone(True,5,True), fixed
    "internal_exam": (False, (2, 1), (True, 5, True), False),
    "external_exam": (False, (2, 1), (False, None, False), True),
    "submission": (True, (0, 0), (True, 5, True), False),
    "project": (True, (0, 0), (True, 5, True), False),
    "trip": (False, (0, 0), (False, None, False), False),
    "activity": (False, (0, 0), (False, None, False), False),
}


@pytest.mark.parametrize("i,type_", list(enumerate(ALL_TYPES)))
def test_each_type_keeps_only_its_fields(client, as_, db, i, type_):
    d = _day(db, 200 + i * 3)
    e = _saved(db, _create(client, as_, _body(db, type_, d)))
    has_prep, blocked, postpone, fixed = EXPECTED[type_]
    assert e.type.value == type_
    assert (e.prep_start is not None) is has_prep
    assert (e.blocked_before, e.blocked_after) == blocked
    assert (e.postponable, e.max_postpone_days, e.allow_advance) == postpone
    assert e.fixed is fixed
    # שדות הרשות של כל הסוגים
    assert (e.duration_minutes, e.teacher_name, e.description, e.internal_notes) == (
        90, "המורה רחל", "תיאור לתלמידות", "הערה פנימית")


def test_every_type_is_covered():
    assert set(EXPECTED) == set(ALL_TYPES)


# ---------------- מבחן חיצוני: קבוע, ושדות הדחייה נעולים (עסקי §5.1.3, טכנולוגי §4.3) ----------------

def test_external_exam_is_fixed_even_without_fixed_field(client, as_, db):
    body = _body(db, "external_exam", _day(db, 222))
    body.pop("fixed")
    e = _saved(db, _create(client, as_, body))
    assert e.fixed is True and e.postponable is False


def test_external_exam_check_constraint_in_database(db):
    owner = db.query(User).filter_by(username="miriam").one()
    for bad_fields in ({"fixed": False, "postponable": False}, {"fixed": True, "postponable": True}):
        db.add(Event(type=EventType.external_exam, title="חיצוני לא תקין", group_type="specialization", group_id=1,
                     date=_day(db, 224), time=time(9, 0), owner_id=owner.id, **bad_fields))
        with pytest.raises(IntegrityError) as ex:
            db.flush()
        assert "ck_events_external_fixed" in str(ex.value)
        db.rollback()


def test_internal_exam_may_be_flexible_and_postponable_in_database(client, as_, db):
    e = _saved(db, _create(client, as_, _body(db, "internal_exam", _day(db, 226))))
    assert e.fixed is False and e.postponable is True


# ---------------- שדות חובה (עסקי §9.1, *) ----------------

@pytest.mark.parametrize("field,value", [
    ("title", "  "), ("fixed", None), ("blocked_before", None),
])
def test_required_fields_for_an_exam(client, as_, db, field, value):
    body = _body(db, "internal_exam", _day(db, 228), **{field: value})
    r = _create(client, as_, body)
    assert r.status_code == 400, r.text
    assert any("֐" <= ch <= "׿" for ch in r.json()["message_he"])


@pytest.mark.parametrize("field", ["fixed", "blocked_before"])
def test_required_fields_cannot_be_omitted(client, as_, db, field):
    body = _body(db, "internal_exam", _day(db, 228))
    body.pop(field)
    assert _create(client, as_, body).status_code == 400


@pytest.mark.parametrize("field", ["type", "title", "group_type", "date", "time"])
def test_basic_required_fields_missing_is_rejected(client, as_, db, field):
    body = _body(db, "trip", _day(db, 228))
    body.pop(field)
    assert _create(client, as_, body).status_code in (400, 422)


def test_blocked_before_not_required_where_not_shown(client, as_, db):
    body = _body(db, "trip", _day(db, 230))
    body.pop("blocked_before")
    body.pop("blocked_after")
    e = _saved(db, _create(client, as_, body))
    assert (e.blocked_before, e.blocked_after) == (0, 0)


def test_blocked_after_defaults_to_zero(client, as_, db):
    body = _body(db, "internal_exam", _day(db, 232))
    body.pop("blocked_after")
    assert _saved(db, _create(client, as_, body)).blocked_after == 0


@pytest.mark.parametrize("field,value", [
    ("blocked_before", -1), ("blocked_after", -2), ("max_postpone_days", 0), ("duration_minutes", 0),
])
def test_numbers_out_of_range_are_rejected(client, as_, db, field, value):
    assert _create(client, as_, _body(db, "internal_exam", _day(db, 234), **{field: value})).status_code == 400


def test_prep_start_after_the_date_is_rejected(client, as_, db):
    d = _day(db, 236)
    r = _create(client, as_, _body(db, "project", d, prep_start=(d + timedelta(days=1)).isoformat()))
    assert r.status_code == 400


def test_max_postpone_days_cleared_when_not_postponable(client, as_, db):
    e = _saved(db, _create(client, as_, _body(db, "submission", _day(db, 238), postponable=False)))
    assert e.max_postpone_days is None and e.postponable is False


def test_edit_before_publish_applies_the_same_rules(client, as_, db):
    d = _day(db, 240)
    eid = _create(client, as_, _body(db, "internal_exam", d)).json()["event"]["id"]
    r = client.put(f"/api/events/{eid}", headers=as_("miriam"), json=_body(db, "external_exam", d, fixed=False))
    e = _saved(db, r)
    assert e.fixed is True and e.postponable is False and e.allow_advance is False
    assert client.put(f"/api/events/{eid}", headers=as_("miriam"),
                      json=_body(db, "internal_exam", d, fixed=None)).status_code == 400


# ---------------- אירוע רק ביום לימודים (טכנולוגי §5.1, החלטה 182) ----------------

@pytest.mark.parametrize("type_", ALL_TYPES)
def test_no_event_on_a_non_school_day_by_default(client, as_, db, type_):
    assert app_settings.get(EXEMPT_KEY) == []
    r = _create(client, as_, _body(db, type_, _saturday(db)))
    assert r.status_code == 400
    assert r.json()["code"] == "not_school_day"


def test_exempt_type_from_settings_may_fall_on_a_day_off(client, as_, db, restore_exempt):
    h = as_("rivka")
    assert client.put(f"/api/settings/{EXEMPT_KEY}", json={"value": ["trip"]}, headers=h).status_code == 200
    sat = _saturday(db, 270)
    _saved(db, _create(client, as_, _body(db, "trip", sat)))
    assert _create(client, as_, _body(db, "internal_exam", sat)).status_code == 400


def test_change_date_to_a_non_school_day_is_rejected(client, as_, db):
    d = _day(db, 280)
    r = _create(client, as_, _body(db, "internal_exam", d, draft=False, confirm_load=True))
    e = _saved(db, r)
    assert e.status.value == "published"
    sat = _saturday(db, 284)
    r = client.post(f"/api/events/{e.id}/change-date", headers=as_("miriam"),
                    json={"date": sat.isoformat(), "reason": "בדיקה"})
    assert r.status_code == 400
    p = client.post(f"/api/events/{e.id}/change-date/preview", headers=as_("miriam"),
                    json={"date": sat.isoformat()}).json()
    assert p["rule_error"]


@pytest.mark.parametrize("value", [["vacation"], ["trip", "trip"], "trip"])
def test_exempt_setting_accepts_only_known_types(client, as_, value, restore_exempt):
    r = client.put(f"/api/settings/{EXEMPT_KEY}", json={"value": value}, headers=as_("rivka"))
    assert r.status_code == 422


def test_exempt_setting_may_be_emptied(client, as_, restore_exempt):
    h = as_("rivka")
    client.put(f"/api/settings/{EXEMPT_KEY}", json={"value": ["activity"]}, headers=h)
    assert client.put(f"/api/settings/{EXEMPT_KEY}", json={"value": []}, headers=h).json()["value"] == []


# ---------------- הרשאות לכל תפקיד, לכל סוג (טכנולוגי §15.3) ----------------

@pytest.mark.parametrize("type_", ALL_TYPES)
def test_create_permissions_per_role_for_every_type(client, as_, db, type_):
    body = _body(db, type_, _day(db, 300 + ALL_TYPES.index(type_) * 2))
    expected = {"chana": 403, "bracha": 403, "sara": 400, "rivka": 400, "hanhala": 403, "talmida": 403}
    got = {who: _create(client, as_, body, who).status_code for who in expected}
    assert got == expected
    assert client.post("/api/events", json=body).status_code == 401
    assert _create(client, as_, body, "miriam").status_code == 200
    # מזכירה בשם מרכזת
    sec = _create(client, as_, {**body, "on_behalf_of": db.query(User).filter_by(username="miriam").one().id}, "sara")
    assert sec.status_code == 200, sec.text
