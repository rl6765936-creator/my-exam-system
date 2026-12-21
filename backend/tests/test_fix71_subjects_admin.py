"""FIX71 (#359, סעיף 2): עריכת מקצועות והתמחויות, והורדה מהבחירה (תשובת המרכזות לשאלה 7, החלטה 1431).

בעלת תפקיד-על מתקנת מקצוע (שם, התמחות, סימון "קודש") והתמחות (שם, צבע), ויכולה להוריד אותם מהבחירה ולהחזיר.
מקצוע או התמחות שהורדו מהבחירה לא מופיעים בטפסים, אבל נשארים במבחנים, בחובות ובהיסטוריה הישנים. אי אפשר להוריד
כשיש מבחנים עתידיים או חובות פתוחות. כל שינוי נרשם בהיסטוריה.
"""
from datetime import time, timedelta
from itertools import count
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.clock import today
from app.models import (
    Debt, DebtReason, Event, EventStatus, EventType, GroupType, History, Specialization, Student, Subject, User,
)

_n = count()


@pytest.fixture()
def made(db):
    """מקצועות, התמחויות ואירועים שנוצרו בבדיקה, ונמחקים בסוף."""
    rows: list = []
    yield rows
    db.rollback()
    for r in reversed(rows):
        obj = db.get(type(r), r.id)
        if obj is not None:
            if isinstance(obj, Event):
                db.query(Debt).filter(Debt.event_id == obj.id).delete()
            db.delete(obj)
            db.flush()
    db.commit()


def _spec(db, made) -> Specialization:
    s = Specialization(name=f"FIX71 התמחות {next(_n)}", color="#123456")
    db.add(s)
    db.commit()
    made.append(s)
    return s


def _subject(db, made, spec: Specialization | None = None) -> Subject:
    s = Subject(name=f"FIX71 מקצוע {next(_n)}", specialization_id=spec.id if spec else None)
    db.add(s)
    db.commit()
    made.append(s)
    return s


def _exam(db, made, *, subject: Subject | None = None, spec: Specialization | None = None, days=10) -> Event:
    owner = db.query(User).filter_by(username="miriam").one()
    e = Event(type=EventType.internal_exam, title=f"FIX71 מבחן {next(_n)}", subject_id=subject.id if subject else None,
              group_type=GroupType.specialization, group_id=spec.id if spec else None, date=today() + timedelta(days=days),
              time=time(9, 0), owner_id=owner.id, status=EventStatus.published)
    db.add(e)
    db.commit()
    made.append(e)
    return e


def _hist(db, kind, sid, action):
    return db.query(History).filter_by(entity_type=kind, entity_id=sid, action=action).count()


def _base(client, as_, kind, sid):
    rows = client.get("/api/basedata", headers=as_("miriam")).json()[kind]
    return next(x for x in rows if x["id"] == sid)


# ======================= מקצוע =======================

def test_super_edits_subject_and_it_is_recorded(client, as_, db, made):
    spec = _spec(db, made)
    s = _subject(db, made)
    new_name = s.name + " מתוקן"
    r = client.put(f"/api/admin/subjects/{s.id}", headers=as_("rivka"),
                   json={"name": new_name, "specialization_id": spec.id, "is_kodesh": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    s2 = db.get(Subject, s.id)
    assert (s2.name, s2.specialization_id, s2.is_kodesh) == (new_name, spec.id, True)
    h = db.query(History).filter_by(entity_type="subject", entity_id=s.id, action="עריכת מקצוע").one()
    assert h.new_value["name"] == new_name and h.old_value["is_kodesh"] is False


def test_edit_subject_duplicate_name_or_missing(client, as_, db, made):
    a, b = _subject(db, made), _subject(db, made)
    r = client.put(f"/api/admin/subjects/{a.id}", headers=as_("rivka"), json={"name": b.name})
    assert r.status_code == 400 and "כבר קיים" in r.text
    r = client.put(f"/api/admin/subjects/{a.id}", headers=as_("rivka"), json={"name": "  "})
    assert r.status_code == 400
    assert client.put("/api/admin/subjects/999999", headers=as_("rivka"), json={"name": "x"}).status_code == 404


@pytest.mark.parametrize("who", ["miriam", "sara"])
def test_only_super_edits_or_retires(client, as_, db, made, who):
    s = _subject(db, made)
    assert client.put(f"/api/admin/subjects/{s.id}", headers=as_(who), json={"name": "x"}).status_code == 403
    assert client.post(f"/api/admin/subjects/{s.id}/active", headers=as_(who),
                       json={"active": False}).status_code == 403


def test_retire_subject_hides_it_from_choice_and_back(client, as_, db, made):
    s = _subject(db, made)
    _exam(db, made, subject=s, days=-30)  # מבחן ישן נשאר
    assert _base(client, as_, "subjects", s.id)["active"] is True
    r = client.post(f"/api/admin/subjects/{s.id}/active", headers=as_("rivka"), json={"active": False})
    assert r.status_code == 200, r.text
    assert _base(client, as_, "subjects", s.id)["active"] is False, "נשאר ברשימה (לשמות במבחנים הישנים), מסומן"
    assert _hist(db, "subject", s.id, "הורדת מקצוע מהבחירה") == 1
    r = client.post(f"/api/admin/subjects/{s.id}/active", headers=as_("rivka"), json={"active": True})
    assert r.status_code == 200
    assert _base(client, as_, "subjects", s.id)["active"] is True
    assert _hist(db, "subject", s.id, "החזרת מקצוע לבחירה") == 1


def test_cannot_retire_subject_with_future_exam(client, as_, db, made):
    s = _subject(db, made)
    _exam(db, made, subject=s, days=10)
    r = client.post(f"/api/admin/subjects/{s.id}/active", headers=as_("rivka"), json={"active": False})
    assert r.status_code == 400 and "מבחן עתידי אחד" in r.text, r.text
    db.expire_all()
    assert db.get(Subject, s.id).active is True


def test_cancelled_future_exam_does_not_block(client, as_, db, made):
    s = _subject(db, made)
    e = _exam(db, made, subject=s, days=10)
    e.status = EventStatus.cancelled
    db.commit()
    r = client.post(f"/api/admin/subjects/{s.id}/active", headers=as_("rivka"), json={"active": False})
    assert r.status_code == 200, r.text


def test_cannot_retire_subject_with_open_debt(client, as_, db, made):
    s = _subject(db, made)
    e = _exam(db, made, subject=s, days=-20)
    st = db.query(Student).first()
    db.add(Debt(student_id=st.id, event_id=e.id, reason=DebtReason.absent, subject_id=s.id))
    db.commit()
    r = client.post(f"/api/admin/subjects/{s.id}/active", headers=as_("rivka"), json={"active": False})
    assert r.status_code == 400 and "חוב השלמה פתוח אחד" in r.text, r.text


def test_retired_subject_cannot_be_chosen_for_a_new_exam(db, made):
    from app.routers.events import _check_selectable
    s = _subject(db, made)
    s.active = False
    db.commit()
    body = SimpleNamespace(subject_id=s.id, group_type=GroupType.home_class, group_id=None)
    with pytest.raises(HTTPException) as ex:
        _check_selectable(db, body, None)
    assert "הורד מהבחירה" in str(ex.value.detail)
    # מבחן ישן שכבר משויך אליו: אפשר לערוך אותו בלי להחליף מקצוע
    _check_selectable(db, body, SimpleNamespace(subject_id=s.id, group_type=None, group_id=None))


# ======================= התמחות =======================

def test_super_edits_specialization_and_it_is_recorded(client, as_, db, made):
    spec = _spec(db, made)
    r = client.put(f"/api/admin/specializations/{spec.id}", headers=as_("rivka"),
                   json={"name": spec.name + " חדש", "color": "#abcdef"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Specialization, spec.id).color == "#abcdef"
    assert _hist(db, "specialization", spec.id, "עריכת התמחות") == 1
    assert client.put("/api/admin/specializations/999999", headers=as_("rivka"),
                      json={"name": "x"}).status_code == 404


def test_retire_specialization_rules(client, as_, db, made):
    spec = _spec(db, made)
    e = _exam(db, made, spec=spec, days=10)
    r = client.post(f"/api/admin/specializations/{spec.id}/active", headers=as_("rivka"), json={"active": False})
    assert r.status_code == 400 and "מבחן עתידי אחד" in r.text, r.text
    e.date = today() - timedelta(days=5)
    db.commit()
    r = client.post(f"/api/admin/specializations/{spec.id}/active", headers=as_("rivka"), json={"active": False})
    assert r.status_code == 200, r.text
    assert _base(client, as_, "specializations", spec.id)["active"] is False
    assert _hist(db, "specialization", spec.id, "הורדת התמחות מהבחירה") == 1


def test_specialization_with_future_exam_of_its_subject_cannot_be_retired(client, as_, db, made):
    spec = _spec(db, made)
    s = _subject(db, made, spec)
    _exam(db, made, subject=s, days=10)
    r = client.post(f"/api/admin/specializations/{spec.id}/active", headers=as_("rivka"), json={"active": False})
    assert r.status_code == 400, r.text
