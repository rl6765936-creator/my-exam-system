"""QA399 (#399, החלטה 1541): אירוע לא נוצר ולא מתפרסם בתאריך שעבר. היום עצמו מותר.

ייבוא לוח (`board_import`) והנתונים הראשוניים (`seed`) כותבים אירועים ישירות ולא דרך נקודות הקצה האלה,
ולכן ממשיכים לקבל גם תאריכים שעברו."""
from datetime import timedelta

import pytest

from app.clock import today
from app.models import Event, EventStatus, Specialization, Subject, User
from app.services.school_calendar import SchoolDays

MSG_EXAM = "אי אפשר לקבוע מבחן בתאריך שעבר"


def _school_day_back(db, n: int = 1):
    sd, d = SchoolDays(db), today() - timedelta(days=n)
    while not sd.is_school_day(d):
        d -= timedelta(days=1)
    return d


def _body(db, d, type_="internal_exam", **kw) -> dict:
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    spec = db.query(Specialization).filter_by(name="חינוך מיוחד").one()
    body = {"type": type_, "title": f"QA399 {type_} {d}", "subject_id": subj.id, "group_type": "specialization",
            "group_id": spec.id, "date": d.isoformat(), "time": "10:00", "duration_minutes": 90, "fixed": False,
            "blocked_before": 0, "blocked_after": 0, "draft": True}
    body.update(kw)
    return body


@pytest.mark.parametrize("draft", [True, False])
def test_create_in_the_past_is_rejected(client, as_, db, draft):
    before = db.query(Event).count()
    r = client.post("/api/events", headers=as_("miriam"), json=_body(db, _school_day_back(db), draft=draft))
    assert r.status_code == 400, r.text
    assert r.json()["message_he"] == MSG_EXAM
    assert r.json()["code"] == "past_date"
    db.expire_all()
    assert db.query(Event).count() == before


def test_old_date_2020_is_rejected_for_a_secretary_too(client, as_, db):
    body = _body(db, _school_day_back(db)).copy()
    body["date"] = "2020-01-01"
    body["on_behalf_of"] = db.query(User).filter_by(username="miriam").one().id
    r = client.post("/api/events", headers=as_("sara"), json=body)
    assert r.status_code == 400, r.text
    assert r.json()["code"] == "past_date", r.text


def test_other_event_types_get_a_generic_message(client, as_, db):
    r = client.post("/api/events", headers=as_("miriam"), json=_body(db, _school_day_back(db), type_="trip"))
    assert r.status_code == 400, r.text
    assert r.json()["message_he"] == "אי אפשר לקבוע אירוע בתאריך שעבר"


def test_today_and_future_are_allowed(client, as_, db):
    sd = SchoolDays(db)
    d = today() + timedelta(days=200)
    while not sd.is_school_day(d):
        d += timedelta(days=1)
    r = client.post("/api/events", headers=as_("miriam"), json=_body(db, d))
    assert r.status_code == 200, r.text
    if sd.is_school_day(today()):
        r = client.post("/api/events", headers=as_("miriam"), json=_body(db, today()))
        assert r.status_code == 200, r.text


def test_publish_of_a_draft_whose_date_has_passed_is_rejected(client, as_, db):
    sd = SchoolDays(db)
    d = today() + timedelta(days=230)
    while not sd.is_school_day(d):
        d += timedelta(days=1)
    eid = client.post("/api/events", headers=as_("miriam"), json=_body(db, d)).json()["event"]["id"]
    e = db.get(Event, eid)
    e.date = _school_day_back(db)  # הטיוטה "הזדקנה"
    db.commit()
    r = client.post(f"/api/events/{eid}/publish", headers=as_("miriam"), json={})
    assert r.status_code == 400, r.text
    assert r.json()["message_he"] == MSG_EXAM
    db.expire_all()
    assert db.get(Event, eid).status == EventStatus.draft


def test_edit_draft_to_a_past_date_is_rejected(client, as_, db):
    sd = SchoolDays(db)
    d = today() + timedelta(days=260)
    while not sd.is_school_day(d):
        d += timedelta(days=1)
    eid = client.post("/api/events", headers=as_("miriam"), json=_body(db, d)).json()["event"]["id"]
    r = client.put(f"/api/events/{eid}", headers=as_("miriam"), json=_body(db, _school_day_back(db)))
    assert r.status_code == 400, r.text
