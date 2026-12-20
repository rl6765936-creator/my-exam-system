"""FIX36 (#289): מבחן ביום שישי רק במקרה חריג (תשובת המרכזות 20.12, ח3; החלטה 1060).

קביעה או הזזה של מבחן ליום שבהגדרה `events.exam_exceptional_weekdays` (ברירת מחדל: שישי) לא נחסמת, אבל
דורשת אישור מפורש (`confirm_friday`), שנרשם בהיסטוריה. שאר סוגי האירועים לא משתנים.
"""
from datetime import date, timedelta

import pytest

from app.clock import today
from app.models import Event, History, Setting, Specialization, Subject
from app.services import app_settings
from app.services.school_calendar import SchoolDays

pytestmark = pytest.mark.exceptional_day  # בלי הסימון האישור כבוי (tests/conftest.py)

KEY = "events.exam_exceptional_weekdays"
ACTION = "אישור מקרה חריג: מבחן ביום שישי"


@pytest.fixture()
def restore(db):
    yield
    db.rollback()
    row = db.get(Setting, KEY)
    row.value, row.updated_by_id, row.updated_at = app_settings.REGISTRY[KEY].default, None, None
    db.commit()
    app_settings.invalidate()


def _weekday(db, offset: int, weekday: int) -> date:
    """יום הלימודים הראשון מ-offset ימים מהיום שחל ביום השבוע המבוקש (שישי = 4)."""
    sd = SchoolDays(db)
    d = today() + timedelta(days=offset)
    while d.weekday() != weekday or not sd.is_school_day(d):
        d += timedelta(days=1)
    return d


def _body(db, type_: str, d: date, **kw) -> dict:
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    spec = db.query(Specialization).filter_by(name="חינוך מיוחד").one()
    body = {
        "type": type_, "title": f"FIX36 – {type_} {d}", "subject_id": subj.id, "group_type": "specialization",
        "group_id": spec.id, "date": d.isoformat(), "time": "10:00", "duration_minutes": 90, "fixed": False,
        "blocked_before": 0, "blocked_after": 0, "draft": False, "confirm_load": True,
        # התנגשות עם מבחן שבדיקה אחרת קבעה לא מפילה את הבדיקה: נשלחת בקשת אישור, והאירוע נשמר כממתין
        "send_request": True,
    }
    body.update(kw)
    return body


def _post(client, as_, body, who="miriam"):
    return client.post("/api/events", headers=as_(who), json=body)


def _actions(db, eid: int) -> list[str]:
    db.expire_all()
    return [h.action for h in db.query(History).filter_by(entity_type="event", entity_id=eid).order_by(History.id)]


def test_exam_on_friday_needs_explicit_confirmation(client, as_, db):
    fri = _weekday(db, 300, 4)
    before = db.query(Event).count()
    r = _post(client, as_, _body(db, "internal_exam", fri))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["saved"] is False
    assert j["exceptional_day"]["code"] == "exceptional_day"
    assert j["exceptional_day"]["date"] == fri.isoformat()
    assert "שישי" in j["exceptional_day"]["message_he"]
    db.expire_all()
    assert db.query(Event).count() == before  # לא נשמר כלום


def test_confirmed_friday_exam_is_saved_and_recorded(client, as_, db):
    fri = _weekday(db, 307, 4)
    r = _post(client, as_, _body(db, "internal_exam", fri, confirm_friday=True))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["saved"] is True, j
    assert ACTION in _actions(db, j["event"]["id"])


def test_secretary_on_behalf_confirmation_is_recorded_with_typed_by(client, as_, db):
    from app.models import User
    miriam = db.query(User).filter_by(username="miriam").one()
    fri = _weekday(db, 314, 4)
    r = _post(client, as_, _body(db, "internal_exam", fri, confirm_friday=True, on_behalf_of=miriam.id), who="sara")
    assert r.json()["saved"] is True, r.text
    db.expire_all()
    h = db.query(History).filter_by(entity_type="event", entity_id=r.json()["event"]["id"], action=ACTION).one()
    assert h.actor.username == "miriam" and h.typed_by.username == "sara"


@pytest.mark.parametrize("type_", ["trip", "activity", "submission"])
def test_other_event_types_are_not_affected(client, as_, db, type_):
    fri = _weekday(db, 321, 4)
    r = _post(client, as_, _body(db, type_, fri))
    assert r.status_code == 200, r.text
    assert "exceptional_day" not in r.json()


def test_exam_on_another_day_is_not_affected(client, as_, db):
    thu = _weekday(db, 328, 3)
    r = _post(client, as_, _body(db, "internal_exam", thu))
    assert "exceptional_day" not in r.json()


def test_draft_is_saved_and_the_confirmation_is_asked_at_publish(client, as_, db):
    fri = _weekday(db, 335, 4)
    r = _post(client, as_, _body(db, "internal_exam", fri, draft=True))
    assert r.json()["saved"] is True
    eid = r.json()["event"]["id"]
    h = as_("miriam")
    p = client.post(f"/api/events/{eid}/publish", headers=h, json={"confirm_load": True, "send_request": True}).json()
    assert p["saved"] is False and p["exceptional_day"]["date"] == fri.isoformat()
    p = client.post(f"/api/events/{eid}/publish", headers=h, json={"confirm_load": True, "send_request": True, "confirm_friday": True}).json()
    assert p["saved"] is True, p
    assert ACTION in _actions(db, eid)


def test_change_date_to_friday_needs_confirmation(client, as_, db):
    thu = _weekday(db, 342, 3)
    r = _post(client, as_, _body(db, "internal_exam", thu, postponable=True, max_postpone_days=10))
    assert r.json()["saved"] is True, r.text
    eid = r.json()["event"]["id"]
    h = as_("miriam")
    fri = _weekday(db, 343, 4)
    pv = client.post(f"/api/events/{eid}/change-date/preview", headers=h, json={"date": fri.isoformat()}).json()
    assert pv["exceptional_day"]["date"] == fri.isoformat()
    j = client.post(f"/api/events/{eid}/change-date", headers=h, json={"date": fri.isoformat(), "reason": "בדיקה"}).json()
    assert j["saved"] is False and j["exceptional_day"], j
    db.expire_all()
    assert db.get(Event, eid).date == thu
    j = client.post(f"/api/events/{eid}/change-date", headers=h,
                    json={"date": fri.isoformat(), "reason": "בדיקה", "send_request": True, "confirm_friday": True}).json()
    assert j["saved"] is True, j
    db.expire_all()
    assert db.get(Event, eid).date == fri or j["status"] == "pending"  # התנגשות: נשלחה בקשת אישור
    assert ACTION in _actions(db, eid)


def test_preview_to_a_regular_day_has_no_exceptional_day(client, as_, db):
    thu = _weekday(db, 363, 3)
    eid = _post(client, as_, _body(db, "internal_exam", thu)).json()["event"]["id"]
    wed = _weekday(db, 370, 2)
    pv = client.post(f"/api/events/{eid}/change-date/preview", headers=as_("miriam"), json={"date": wed.isoformat()}).json()
    assert pv["exceptional_day"] is None


def test_empty_setting_turns_the_confirmation_off(client, as_, db, restore):
    assert client.put(f"/api/settings/{KEY}", json={"value": []}, headers=as_("rivka")).status_code == 200
    fri = _weekday(db, 377, 4)
    r = _post(client, as_, _body(db, "internal_exam", fri))
    assert r.json()["saved"] is True, r.text
    assert ACTION not in _actions(db, r.json()["event"]["id"])


def test_setting_accepts_only_weekdays(client, as_, restore):
    h = as_("rivka")
    assert client.put(f"/api/settings/{KEY}", json={"value": ["sat"]}, headers=h).status_code == 422
    assert client.put(f"/api/settings/{KEY}", json={"value": ["thu", "fri"]}, headers=h).json()["value"] == ["thu", "fri"]
