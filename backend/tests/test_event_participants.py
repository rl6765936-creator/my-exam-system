"""משימה 018: רשימת משתתפות באירוע.

עסקי §5.1.4, §9.2 · טכנולוגי §4.3 (event_participants: origin, manually_excluded) · UML §9, §12.

- ביצירת אירוע הרשימה נבנית מכל הקבוצה (origin=group).
- המרכזת מוציאה תלמידה: היא מסומנת "הוצאה ידנית" ולא חוזרת אוטומטית.
- הוספה רק מקבוצות שבאחריות המרכזת (origin=manual).
- המנוע עובד רק עם manually_excluded=false.
"""
from datetime import timedelta

import pytest

from app.clock import today
from app.models import (
    Event, EventParticipant, GroupType, ParticipantOrigin, Specialization, Student, Subject, User,
)
from app.services import bus
from app.services.groups import group_students, participant_ids
from app.services.school_calendar import SchoolDays

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)


def _day(db, n: int):
    return SchoolDays(db).next_school_day(today() + timedelta(days=n))


def _user(db, username: str) -> User:
    return db.query(User).filter_by(username=username).one()


def _spec(db, name: str) -> Specialization:
    return db.query(Specialization).filter_by(name=name).one()


def _members(db, spec_name: str) -> set[int]:
    return {s.id for s in group_students(db, GroupType.specialization, _spec(db, spec_name).id)}


def _exam(db, subject: str, spec: str, d, **kw) -> dict:
    body = {"type": "internal_exam", "title": f"מבחן 018 – {subject}",
            "subject_id": db.query(Subject).filter_by(name=subject).one().id,
            "group_type": "specialization", "group_id": _spec(db, spec).id, "date": d.isoformat(), "time": "09:00",
            "blocked_before": 0, "fixed": False, "confirm_load": True,
            # כמה בדיקות כאן נופלות על אותו יום לימודים, וההתנגשות היא עם אירוע של המרכזת עצמה. מאז E3 (#150,
            # החלטה 400) התנגשות לא נשמרת בשקט, ולכן הבדיקות (שעוסקות ברשימה ולא בהתנגשות) מאשרות במקום
            "send_request": True}
    body.update(kw)
    return body


def _rows(db, eid: int) -> dict[int, EventParticipant]:
    db.expire_all()
    return {p.student_id: p for p in db.query(EventParticipant).filter_by(event_id=eid).all()}


def _create(client, as_, db, who: str, body: dict) -> int:
    r = client.post("/api/events", headers=as_(who), json=body)
    assert r.status_code == 200, r.text
    assert r.json()["saved"] is True, r.json()
    return r.json()["event"]["id"]


def _only_in(db, inside: str, outside: tuple[str, ...]) -> int:
    """תלמידה שנמצאת בהתמחות inside ולא באף אחת מ-outside."""
    out = set().union(*(_members(db, o) for o in outside))
    return sorted(_members(db, inside) - out)[0]


# ---------------- המודל (טכנולוגי §4.3) ----------------

def test_origin_is_group_or_manual():
    assert {o.value for o in ParticipantOrigin} == {"group", "manual"}


def test_participants_table_uses_the_spec_column_names():
    cols = set(EventParticipant.__table__.columns.keys())
    assert {"event_id", "student_id", "origin", "manually_excluded"} <= cols
    assert "how" not in cols and "excluded" not in cols


def test_origin_outside_the_enum_is_rejected_by_the_database(db):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    e = db.query(Event).first()
    sid = db.query(Student).first().id
    with pytest.raises(IntegrityError):
        db.execute(text("INSERT INTO event_participants (event_id, student_id, origin, manually_excluded, pending_add) "
                        "VALUES (:e, :s, 'auto_join', false, false)"), {"e": e.id, "s": sid})
        db.flush()
    db.rollback()


# ---------------- יצירה: כל הקבוצה ----------------

def test_creating_an_event_adds_the_whole_group(client, as_, db):
    eid = _create(client, as_, db, "miriam", _exam(db, "לקויות למידה", "חינוך מיוחד", _day(db, 230)))
    rows = _rows(db, eid)
    assert set(rows) == _members(db, "חינוך מיוחד")
    assert all(p.origin == ParticipantOrigin.group and p.manually_excluded is False for p in rows.values())


def test_event_view_lists_participants_with_origin_and_exclusion(client, as_, db):
    eid = _create(client, as_, db, "miriam", _exam(db, "לקויות למידה", "חינוך מיוחד", _day(db, 231)))
    out = client.get(f"/api/events/{eid}", headers=as_("miriam")).json()
    assert out["students_count"] == len(_members(db, "חינוך מיוחד"))
    p = out["participants"][0]
    assert p["origin"] == "group" and p["manually_excluded"] is False


# ---------------- הוצאה ידנית ----------------

def test_excluded_student_is_marked_manually_excluded(client, as_, db):
    members = sorted(_members(db, "חינוך מיוחד"))
    out_id = members[0]
    eid = _create(client, as_, db, "miriam",
                  _exam(db, "לקויות למידה", "חינוך מיוחד", _day(db, 232), exclude_ids=[out_id]))
    rows = _rows(db, eid)
    assert rows[out_id].manually_excluded is True
    assert rows[out_id].origin == ParticipantOrigin.group
    assert all(not rows[s].manually_excluded for s in members[1:])
    view = client.get(f"/api/events/{eid}", headers=as_("miriam")).json()
    assert view["students_count"] == len(members) - 1
    assert next(p for p in view["participants"] if p["student_id"] == out_id)["manually_excluded"] is True


def test_engine_works_only_with_students_not_excluded(client, as_, db):
    members = sorted(_members(db, "חינוך מיוחד"))
    eid = _create(client, as_, db, "miriam",
                  _exam(db, "לקויות למידה", "חינוך מיוחד", _day(db, 233), exclude_ids=[members[0]]))
    db.expire_all()
    e = db.get(Event, eid)
    assert members[0] not in participant_ids(e)
    assert participant_ids(e) == set(members[1:])


def test_excluded_student_stays_out_when_she_rejoins_the_group(client, as_, db):
    """עסקי §5.1.4.3: תלמידה שהוצאה ידנית נשארת בחוץ, גם אחרי יציאה מהקבוצה וחזרה אליה."""
    spec = _spec(db, "חינוך מיוחד")
    sid = sorted(_members(db, "חינוך מיוחד"))[1]
    eid = _create(client, as_, db, "miriam",
                  _exam(db, "לקויות למידה", "חינוך מיוחד", _day(db, 234), exclude_ids=[sid]))
    st = db.get(Student, sid)
    g = [(GroupType.specialization.value, spec.id)]
    bus.publish(db, bus.GroupMembershipChanged(student=st, joined=[], left=g))
    bus.publish(db, bus.GroupMembershipChanged(student=st, joined=g, left=[]))
    db.commit()
    rows = _rows(db, eid)
    assert rows[sid].manually_excluded is True


def test_editing_a_draft_keeps_the_manual_exclusion(client, as_, db):
    members = sorted(_members(db, "חינוך מיוחד"))
    body = _exam(db, "לקויות למידה", "חינוך מיוחד", _day(db, 235), exclude_ids=[members[2]], draft=True)
    eid = _create(client, as_, db, "miriam", body)
    body["title"] = "מבחן 018 – אחרי עריכה"
    r = client.put(f"/api/events/{eid}", headers=as_("miriam"), json=body)
    assert r.status_code == 200, r.text
    assert _rows(db, eid)[members[2]].manually_excluded is True


def test_removal_after_publish_marks_manually_excluded(client, as_, db):
    sid = sorted(_members(db, "חינוך מיוחד"))[3]
    eid = _create(client, as_, db, "miriam", _exam(db, "לקויות למידה", "חינוך מיוחד", _day(db, 236)))
    r = client.post(f"/api/events/{eid}/participants", headers=as_("miriam"),
                    json={"remove": [sid], "reason": "פטורה מהמבחן"})
    assert r.status_code == 200, r.text
    assert _rows(db, eid)[sid].manually_excluded is True


# ---------------- הוספה רק מקבוצות שבאחריות ----------------

def test_coordinator_adds_a_student_from_another_group_in_her_scope(client, as_, db):
    extra = _only_in(db, "גרפיקה", ("מחשבים",))  # גרפיקה של חנה, לא בקבוצת האירוע
    eid = _create(client, as_, db, "chana",
                  _exam(db, "מבני נתונים", "מחשבים", _day(db, 237), add_ids=[extra]))
    rows = _rows(db, eid)
    assert rows[extra].origin == ParticipantOrigin.manual and rows[extra].manually_excluded is False
    assert set(rows) == _members(db, "מחשבים") | {extra}


def test_cannot_add_a_student_from_a_group_outside_her_scope(client, as_, db):
    stranger = _only_in(db, "חינוך מיוחד", ("מחשבים", "גרפיקה"))  # רק אצל מרים
    before = db.query(Event).count()
    r = client.post("/api/events", headers=as_("chana"),
                    json=_exam(db, "מבני נתונים", "מחשבים", _day(db, 238), add_ids=[stranger]))
    assert r.status_code == 403
    assert r.json()["message_he"] == "אפשר להוסיף רק תלמידות מקבוצות שבאחריות המרכזת"
    db.expire_all()
    assert db.query(Event).count() == before


def test_secretary_on_behalf_can_add_only_from_the_coordinators_groups(client, as_, db):
    stranger = _only_in(db, "חינוך מיוחד", ("מחשבים", "גרפיקה"))
    chana = _user(db, "chana")
    r = client.post("/api/events", headers=as_("sara"),
                    json=_exam(db, "מבני נתונים", "מחשבים", _day(db, 239), add_ids=[stranger], on_behalf_of=chana.id))
    assert r.status_code == 403


def test_cannot_add_after_publish_from_outside_her_scope(client, as_, db):
    stranger = _only_in(db, "חינוך מיוחד", ("מחשבים", "גרפיקה"))
    eid = _create(client, as_, db, "chana", _exam(db, "מבני נתונים", "מחשבים", _day(db, 240)))
    r = client.post(f"/api/events/{eid}/participants", headers=as_("chana"),
                    json={"add": [stranger], "reason": "בדיקה"})
    assert r.status_code == 403
    assert stranger not in _rows(db, eid)


def test_adding_back_an_excluded_student_clears_the_mark(client, as_, db):
    sid = sorted(_members(db, "מחשבים"))[0]
    eid = _create(client, as_, db, "chana",
                  _exam(db, "מבני נתונים", "מחשבים", _day(db, 241), exclude_ids=[sid]))
    r = client.post(f"/api/events/{eid}/participants", headers=as_("chana"),
                    json={"add": [sid], "reason": "חזרה למבחן"})
    assert r.status_code == 200, r.text
    assert _rows(db, eid)[sid].manually_excluded is False


# ---------------- מועמדות להוספה ----------------

def test_candidates_are_the_students_of_her_groups(client, as_, db):
    r = client.get("/api/participant-candidates?event_type=internal_exam", headers=as_("chana"))
    assert r.status_code == 200, r.text
    ids = {c["student_id"] for c in r.json()}
    assert ids == _members(db, "מחשבים") | _members(db, "גרפיקה")
    row = next(c for c in r.json() if c["student_id"] == _only_in(db, "גרפיקה", ("מחשבים",)))
    assert row["groups"] == ["גרפיקה"]
    assert row["name"]


def test_secretary_gets_the_candidates_of_the_coordinator_she_acts_for(client, as_, db):
    miriam = _user(db, "miriam")
    r = client.get(f"/api/participant-candidates?event_type=internal_exam&on_behalf_of={miriam.id}",
                   headers=as_("sara"))
    assert r.status_code == 200
    assert {c["student_id"] for c in r.json()} == _members(db, "חינוך מיוחד")
    assert client.get("/api/participant-candidates?event_type=internal_exam", headers=as_("sara")).status_code == 400


def test_event_candidates_follow_the_event_owner(client, as_, db):
    eid = _create(client, as_, db, "chana", _exam(db, "מבני נתונים", "מחשבים", _day(db, 242)))
    r = client.get(f"/api/events/{eid}/candidates", headers=as_("chana"))
    assert r.status_code == 200
    assert {c["student_id"] for c in r.json()} == _members(db, "מחשבים") | _members(db, "גרפיקה")
    assert client.get(f"/api/events/{eid}/candidates", headers=as_("miriam")).status_code == 403


# ---------------- הרשאות לכל תפקיד (טכנולוגי §15.3) ----------------

@pytest.mark.parametrize("who", ALL)
def test_participant_candidates_by_role(client, as_, db, who):
    allowed = {COORD: 200, KODESH: 200, SEC: 400, SUPER: 400}  # מזכירה בלי "בשם מרכזת": 400
    r = client.get("/api/participant-candidates?event_type=internal_exam", headers=as_(who))
    assert r.status_code == allowed.get(who, 403), r.text


@pytest.fixture(scope="module")
def on_behalf_event(client):
    """אירוע של מרים שמזכירה יצרה בשמה (כך שגם המזכירה מנהלת אותו)."""
    from app.db import SessionLocal
    from tests.conftest import login
    db = SessionLocal()
    try:
        miriam = _user(db, "miriam")
        r = client.post("/api/events", headers=login(client, "sara"),
                        json=_exam(db, "לקויות למידה", "חינוך מיוחד", _day(db, 243), on_behalf_of=miriam.id,
                                   confirm_friday=True))  # FIX36: פיקסצ'ר של מודול רץ לפני הכיבוי ב-conftest
        assert r.status_code == 200, r.text
        return r.json()["event"]["id"]
    finally:
        db.close()


@pytest.mark.parametrize("who,code", [(STUDENT, 403), (COORD, 200), (KODESH, 403), (SEC, 200), (SUPER, 200),
                                      (MGMT, 403), ("chana", 403)])
def test_event_candidates_by_role(client, as_, on_behalf_event, who, code):
    assert client.get(f"/api/events/{on_behalf_event}/candidates", headers=as_(who)).status_code == code


@pytest.mark.parametrize("who,code", [(STUDENT, 403), (KODESH, 403), (MGMT, 403), ("chana", 403),
                                      (COORD, 200), (SEC, 200), (SUPER, 200)])
def test_change_participants_by_role(client, as_, db, on_behalf_event, who, code):
    r = client.post(f"/api/events/{on_behalf_event}/participants", headers=as_(who),
                    json={"remove": [], "add": [], "reason": "בדיקת הרשאות"})
    assert r.status_code == code, r.text
