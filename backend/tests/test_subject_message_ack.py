"""V5: "ראיתי" של תלמידה על ההודעה הקבועה של מרכזת. נוסח ששונה – שוב לא נקרא."""
from uuid import uuid4

import pytest

from app.models import CoordinatorPreference, Student, StudentMessageAck, StudentStatus, User
from app.services import coordinator_prefs as cp

LIST = "/api/me/subject-messages"
ALL = ("talmida", "miriam", "bracha", "sara", "rivka", "leah")


@pytest.fixture(autouse=True)
def clean(db):
    yield
    db.rollback()
    db.query(StudentMessageAck).delete()
    db.query(CoordinatorPreference).delete()
    db.commit()


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _say(db, text):
    m = _user(db, "miriam")
    cp.set_values(db, m, {"subject.student_message": text}, actor=m)
    db.commit()
    return m


def _mine(client, as_, m):
    r = client.get(LIST, headers=as_("talmida"))
    assert r.status_code == 200, r.text
    return next(x for x in r.json() if x["coordinator_id"] == m.id)


def _seen(client, as_, m):
    return client.post(f"{LIST}/{m.id}/seen", headers=as_("talmida"))


@pytest.mark.parametrize("who", ALL)
def test_permissions(client, as_, db, who):
    m = _say(db, "שלום")
    r = client.get(LIST, headers=as_(who))
    assert r.status_code == (200 if who == "talmida" else 403), r.text
    r = client.post(f"{LIST}/{m.id}/seen", headers=as_(who))
    assert r.status_code == (200 if who == "talmida" else 403), r.text


def test_requires_login(client):
    assert client.post(f"{LIST}/1/seen").status_code == 401


def test_unseen_by_default_then_idempotent_ack(client, as_, db):
    m = _say(db, "שעות קבלה ביום שני")
    assert _mine(client, as_, m)["seen"] is False
    assert _seen(client, as_, m).json()["seen"] is True
    assert _seen(client, as_, m).status_code == 200  # שוב: לא נכשל ולא כופל
    assert _mine(client, as_, m)["seen"] is True
    assert db.query(StudentMessageAck).count() == 1


def test_changed_text_is_unseen_again_and_can_be_seen_again(client, as_, db):
    m = _say(db, "נוסח א")
    _seen(client, as_, m)
    _say(db, "נוסח ב")
    assert _mine(client, as_, m)["seen"] is False
    _seen(client, as_, m)
    assert _mine(client, as_, m)["seen"] is True
    assert db.query(StudentMessageAck).count() == 1
    # אותו נוסח שנשמר שוב (בלי שינוי) – נשאר נקרא
    _say(db, "נוסח ב")
    assert _mine(client, as_, m)["seen"] is True


def test_other_student_is_unaffected(client, as_, db):
    m = _say(db, "הודעה לכולן")
    talmida = _user(db, "talmida").student
    other = Student(first_name="א", last_name="ב", national_id=uuid4().hex[:9], home_class_id=talmida.home_class_id)
    other.specializations = list(talmida.specializations)
    db.add(other)
    db.commit()
    _seen(client, as_, m)
    assert [x["seen"] for x in cp.messages_for_student(db, talmida) if x["coordinator_id"] == m.id] == [True]
    assert [x["seen"] for x in cp.messages_for_student(db, other) if x["coordinator_id"] == m.id] == [False]
    # שינוי נוסח: אצל שתיהן לא נקרא
    _say(db, "נוסח חדש")
    assert all(not x["seen"] for x in cp.messages_for_student(db, talmida) + cp.messages_for_student(db, other))
    db.delete(other)
    db.commit()


def test_unknown_or_foreign_coordinator_is_404(client, as_, db):
    _say(db, "שלום")
    sec = _user(db, "sara")  # לא מרכזת
    assert client.post(f"{LIST}/{sec.id}/seen", headers=as_("talmida")).status_code == 404
    assert client.post(f"{LIST}/999999/seen", headers=as_("talmida")).status_code == 404
    assert db.query(StudentMessageAck).count() == 0


def test_graduate_gets_empty_list(db):
    _say(db, "שלום")
    st = _user(db, "talmida").student
    assert cp.messages_for_student(db, st)
    st.status = StudentStatus.graduate
    try:
        assert cp.messages_for_student(db, st) == []
    finally:
        db.rollback()
