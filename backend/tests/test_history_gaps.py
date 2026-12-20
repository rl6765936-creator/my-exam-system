"""פעולות שלא נרשמו, או נרשמו בלי תוכן, בהיסטוריה (FIX49, #312; החלטות 1180–1183)."""
import uuid
from datetime import timedelta

import pytest

from app.clock import now
from app.models import (
    ApprovalDecision, ApprovalRequest, Clash, Event, EventParticipant, EventStatus, History, HomeClass, Notification,
    RequestKind, Role, Specialization, Student, Subject, User,
)
from app.services.history_view import changes
from app.services.util import with_check_digit

SEC, SUPER = "sara", "leah"


def _nid() -> str:
    return with_check_digit("2" + str(uuid.uuid4().int)[:7])


def _hist(client, headers, etype, eid, action):
    r = client.get(f"/api/history/{etype}/{eid}", headers=headers)
    assert r.status_code == 200, r.text
    return [x for x in r.json() if x["action"] == action]


def _by_field(row) -> dict:
    return {c["field"]: (c["label"], c["old"], c["new"]) for c in row["changes"]}


@pytest.fixture()
def student(client, as_, db):
    """תלמידה חדשה בלי שיוך. נמחקת בסוף עם ההיסטוריה שלה."""
    body = {"first_name": "נועה", "last_name": "היסטוריה", "national_id": _nid(), "phone": "0501234567"}
    r = client.post("/api/students", headers=as_(SEC), json=body)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    yield sid, body
    db.rollback()
    db.expire_all()
    db.query(EventParticipant).filter_by(student_id=sid).delete()
    db.query(Notification).filter_by(student_id=sid).delete()
    for c in db.query(Clash).filter(Clash.source == "join").all():
        if sid in (c.student_ids or []):
            db.delete(c)
    db.query(History).filter_by(entity_type="student", entity_id=sid).delete()
    s = db.get(Student, sid)
    s.specializations = []
    db.flush()
    db.delete(s)
    db.commit()


@pytest.fixture()
def dvora(client, as_, db):
    """גוף PUT של המרכזת dvora כפי שהיא, עם החזרה למצב הקודם בסוף."""
    u = db.query(User).filter_by(username="dvora").one()
    body = {"username": u.username, "full_name": u.full_name, "phone": u.phone, "email": u.email,
            "roles": list(u.roles), "perms": list(u.perms or []), "specialization_ids": [s.id for s in u.specializations]}
    yield u.id, body
    r = client.put(f"/api/admin/users/{u.id}", headers=as_(SUPER), json=body)
    assert r.status_code == 200, r.text


# ---------- תלמידה ----------

def test_every_edited_student_field_is_recorded(client, as_, student):
    sid, body = student
    h = as_(SEC)
    nid = _nid()
    r = client.put(f"/api/students/{sid}", headers=h, json={
        **body, "national_id": nid, "first_name": "שירה", "graduation_year": 2031, "stop_reminders": True})
    assert r.status_code == 200, r.text
    rows = _hist(client, h, "student", sid, "עריכת פרטים")
    assert len(rows) == 1
    assert _by_field(rows[0]) == {  # רק מה שהשתנה: בלי שם משפחה, טלפון ומייל
        "first_name": ("שם פרטי", "נועה", "שירה"),
        "national_id": ("ת\"ז", body["national_id"], nid),
        "graduation_year": ("שנת סיום", "—", "2031"),
        "stop_reminders": ("הפסקת תזכורות", "לא", "כן"),
    }


def test_saving_student_without_changes_records_nothing(client, as_, student):
    sid, body = student
    h = as_(SEC)
    r = client.put(f"/api/students/{sid}", headers=h, json={**body, "email": ""})  # מייל ריק = אין מייל
    assert r.status_code == 200, r.text
    assert _hist(client, h, "student", sid, "עריכת פרטים") == []


def test_membership_change_is_readable(client, as_, db, student):
    sid, body = student
    h = as_(SEC)
    hc, sp = db.query(HomeClass).first(), db.query(Specialization).first()
    for spec_ids in ([], [sp.id]):
        r = client.put(f"/api/students/{sid}", headers=h,
                       json={**body, "home_class_id": hc.id, "specialization_ids": spec_ids})
        assert r.status_code == 200, r.text
    rows = _hist(client, h, "student", sid, "שינוי שיוך")
    assert [_by_field(x) for x in rows] == [
        {"home_class_id": ("כיתת אם", "—", hc.name)},
        {"specializations": ("התמחויות", "—", sp.name)},
    ]
    assert _hist(client, h, "student", sid, "עריכת פרטים") == []  # רק השיוך השתנה


def test_old_membership_records_are_readable(db):
    """רשומות שנשמרו לפני התיקון, כרשימת זוגות."""
    hc, sp = db.query(HomeClass).first(), db.query(Specialization).first()
    h = History(entity_type="student", entity_id=1, action="שינוי שיוך", old_value=[["specialization", sp.id]],
                new_value=[["home_class", hc.id], ["specialization", sp.id]])
    assert changes(db, h) == [{"field": "home_class_id", "label": "כיתת אם", "old": "—", "new": hc.name}]


# ---------- משתמשת ----------

def test_admin_edit_of_user_details_is_recorded(client, as_, dvora):
    uid, body = dvora
    h = as_(SUPER)
    before = len(_hist(client, h, "user", uid, "עריכת פרטים"))
    perms_before = len(_hist(client, h, "user", uid, "שינוי הרשאות"))
    new = {**body, "full_name": body["full_name"] + " ש", "email": "fix49@example.com"}
    assert client.put(f"/api/admin/users/{uid}", headers=h, json=new).status_code == 200
    rows = _hist(client, h, "user", uid, "עריכת פרטים")
    assert len(rows) == before + 1
    assert _by_field(rows[-1]) == {"full_name": ("שם מלא", body["full_name"], new["full_name"]),
                                   "email": ("מייל", body["email"] or "—", "fix49@example.com")}
    # שמירה חוזרת בלי שינוי לא רושמת כלום
    assert client.put(f"/api/admin/users/{uid}", headers=h, json=new).status_code == 200
    assert len(_hist(client, h, "user", uid, "עריכת פרטים")) == before + 1
    assert len(_hist(client, h, "user", uid, "שינוי הרשאות")) == perms_before


def test_permission_change_is_in_hebrew_and_only_what_changed(client, as_, db, dvora):
    uid, body = dvora
    h = as_(SUPER)
    sp = next(s for s in db.query(Specialization).all() if s.id not in body["specialization_ids"])
    assert "kodesh" not in body["perms"]
    r = client.put(f"/api/admin/users/{uid}", headers=h, json={
        **body, "perms": ["kodesh"], "specialization_ids": [*body["specialization_ids"], sp.id]})
    assert r.status_code == 200, r.text
    got = _by_field(_hist(client, h, "user", uid, "שינוי הרשאות")[-1])
    assert set(got) == {"perms", "specializations"}  # התפקידים לא השתנו
    assert got["perms"] == ("הרשאות", "—", "כיתות אם וכל המוסד")
    assert got["specializations"][0] == "התמחויות" and sp.name in got["specializations"][2]


def test_role_codes_are_shown_in_hebrew(db):
    h = History(entity_type="user", entity_id=1, action="שינוי הרשאות", old_value={"roles": ["coordinator"]},
                new_value={"roles": ["coordinator", "super_role"]})
    assert [(c["old"], c["new"]) for c in changes(db, h)] == [("מרכזת", "מרכזת, תפקיד-על")]


# ---------- העברת מקצוע ----------

def test_subject_transfer_is_recorded_on_events_and_pending_votes(client, as_, db):
    ev = (db.query(Event).join(Subject, Subject.id == Event.subject_id)
          .filter(Event.status == EventStatus.published, Event.owner_id == Subject.coordinator_id)
          .order_by(Event.id).first())
    subj_id, eid, frm = ev.subject_id, ev.id, db.get(User, ev.owner_id)
    to = next(u for u in db.query(User).order_by(User.id).all() if u.has(Role.coordinator) and u.id != frm.id and u.active)
    req = ApprovalRequest(event_id=eid, kind=RequestKind.date, requester_id=to.id, due_at=now() + timedelta(days=3))
    req.decisions = [ApprovalDecision(approver_id=frm.id)]
    db.add(req)
    db.commit()
    rid, h = req.id, as_(SUPER)
    url = f"/api/admin/subjects/{subj_id}/transfer"
    try:
        r = client.post(url, headers=h, json={"to_user_id": to.id})
        assert r.status_code == 200, r.text
        rows = _hist(client, h, "event", eid, "העברת מקצוע")
        assert len(rows) == 1 and rows[0]["actor"] == db.query(User).filter_by(username=SUPER).one().full_name
        assert _by_field(rows[0]) == {"owner_id": ("מרכזת", frm.full_name, to.full_name)}
        votes = _hist(client, h, "approval", rid, "המאשרת הוחלפה (העברת מקצוע)")
        assert [_by_field(x) for x in votes] == [{"approver_id": ("מאשרת", frm.full_name, to.full_name)}]
        # העברה לאותה מרכזת לא מחליפה איש, ולא נרשמת באירועים
        assert client.post(url, headers=h, json={"to_user_id": to.id}).status_code == 200
        assert len(_hist(client, h, "event", eid, "העברת מקצוע")) == 1
    finally:
        client.post(url, headers=h, json={"to_user_id": frm.id})
        db.expire_all()
        db.query(History).filter_by(entity_type="approval", entity_id=rid).delete()
        db.delete(db.get(ApprovalRequest, rid))
        db.commit()


# ---------- מועד השלמה ----------

def test_session_change_fields_have_labels(db):
    """"שינוי מועד השלמה" שומר subjects ו-exams; קודם הוצגו תחת "פרט"."""
    h = History(entity_type="slot", entity_id=1, action="שינוי מועד השלמה",
                old_value={"subjects": ["חשבון"], "exams": []}, new_value={"subjects": ["חשבון"], "exams": ["מבחן א"]})
    assert [c["label"] for c in changes(db, h)] == ["מקצועות", "מבחנים"]
