"""הודעה לכל הכיתה (U10, #449): הרשאות לכל תפקיד, ספירת נמענות, ערוצים, חלון השעות לצינתוק ו"מי ראתה"."""
from datetime import datetime, timedelta

import pytest

from app import clock
from app.clock import today
from app.models import (
    ClassMessage, ClassMessageRecipient, EmailOutbox, GroupType, HomeClass, Notification, Specialization, Student,
    StudentStatus, User,
)
from app.services import app_settings, class_messages as svc, jobs, voice
from app.services.groups import group_students

COORD, KODESH, SEC, SUPER, MGMT, STUDENT = "miriam", "bracha", "sara", "rivka", "leah", "talmida"
URL = "/api/class-messages"


class RecordingProvider(voice.VoiceProvider):
    name = "recording-u10"
    sent: list[tuple[str, str]] = []

    def schedule_call(self, phone, message, at=None):
        type(self).sent.append((phone, message))
        return f"rec-{len(type(self).sent)}"

    def get_status(self, provider_ref):
        return voice.SENT


@pytest.fixture()
def fake(monkeypatch):
    from app.config import settings
    RecordingProvider.sent = []
    monkeypatch.setitem(voice.PROVIDERS, "recording-u10", RecordingProvider)
    monkeypatch.setattr(settings, "caller_backend", "recording-u10")
    return RecordingProvider


@pytest.fixture()
def tx():
    """כל בדיקה בטרנזקציה חיצונית שמתבטלת בסוף (commit של נקודות הקצה הופך ל-savepoint)."""
    from sqlalchemy.orm import Session
    from app.db import engine
    conn = engine.connect()
    outer = conn.begin()
    s = Session(bind=conn, autoflush=False, expire_on_commit=False, join_transaction_mode="create_savepoint")
    yield s
    s.close()
    outer.rollback()
    conn.close()


@pytest.fixture()
def api(tx):
    from app.db import get_db
    from app.main import app

    def _db():
        yield tx
    app.dependency_overrides[get_db] = _db
    yield
    app.dependency_overrides.pop(get_db, None)


def _spec(db, name="חינוך מיוחד") -> Specialization:
    return db.query(Specialization).filter_by(name=name).one()


def _other_spec(db) -> Specialization:
    return db.query(Specialization).filter(Specialization.name != "חינוך מיוחד").order_by(Specialization.id).first()


def _class(db) -> HomeClass:
    return db.query(HomeClass).order_by(HomeClass.id).first()


def _target(gt: GroupType, gid: int | None) -> dict:
    return {"group_type": gt.value, "group_id": gid}


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _msg(**over) -> dict:
    return {"title": "שינוי בחדר", "body": "המבחן מחר בחדר 12", **over}


# ---------------- הרשאות ----------------

@pytest.mark.parametrize("who,code", [(STUDENT, 403), (COORD, 200), (KODESH, 200), (SEC, 200), (SUPER, 200), (MGMT, 200)])
def test_list_and_options_roles(client, as_, api, who, code):
    assert client.get(URL, headers=as_(who)).status_code == code
    assert client.get(f"{URL}/options", headers=as_(who)).status_code == code


def test_no_login_is_401(client, api):
    assert client.get(URL).status_code == 401
    assert client.post(URL, json=_msg()).status_code == 401


@pytest.mark.parametrize("who,code", [(STUDENT, 403), (COORD, 200), (KODESH, 403), (SEC, 200), (SUPER, 200), (MGMT, 200)])
def test_send_to_specialization_by_role(client, as_, api, tx, who, code):
    """מרכזת – רק להתמחות שבתחום שלה (מרים: חינוך מיוחד; ברכה, קודש, לא). מזכירה ותפקיד-על – לכל קבוצה."""
    body = _msg(targets=[_target(GroupType.specialization, _spec(tx).id)])
    assert client.post(f"{URL}/preview", json=body, headers=as_(who)).status_code == code
    assert client.post(URL, json=body, headers=as_(who)).status_code == code


def test_coordinator_outside_scope_is_403(client, as_, api, tx):
    other = _other_spec(tx)
    r = client.post(URL, json=_msg(targets=[_target(GroupType.specialization, other.id)]), headers=as_(COORD))
    assert r.status_code == 403
    # גם תלמידה שנבחרה אחת אחת מחוץ לתחום
    outside = [s for s in group_students(tx, GroupType.specialization, other.id)
               if _spec(tx) not in s.specializations]
    if outside:
        r = client.post(URL, json=_msg(student_ids=[outside[0].id]), headers=as_(COORD))
        assert r.status_code == 403
    assert tx.query(ClassMessage).count() == 0


def test_kodesh_coordinator_sends_to_home_class_and_institution(client, as_, api, tx):
    for t in (_target(GroupType.home_class, _class(tx).id), _target(GroupType.institution, None)):
        assert client.post(f"{URL}/preview", json={"targets": [t]}, headers=as_(KODESH)).status_code == 200
    assert client.post(f"{URL}/preview", json={"targets": [_target(GroupType.home_class, _class(tx).id)]},
                       headers=as_(COORD)).status_code == 403


def test_detail_visible_to_sender_and_secretary_only(client, as_, api, tx):
    r = client.post(URL, json=_msg(targets=[_target(GroupType.specialization, _spec(tx).id)]), headers=as_(COORD))
    mid = r.json()["id"]
    for who, code in [(COORD, 200), (SEC, 200), (SUPER, 200), (MGMT, 200), (KODESH, 403), (STUDENT, 403)]:
        assert client.get(f"{URL}/{mid}", headers=as_(who)).status_code == code, who
    assert client.get(f"{URL}/999999", headers=as_(SEC)).status_code == 404


# ---------------- ספירת נמענות ----------------

def test_preview_counts_unique_active_students(client, as_, api, tx):
    spec, cls = _spec(tx), _class(tx)
    a = {s.id for s in group_students(tx, GroupType.specialization, spec.id)}
    b = {s.id for s in group_students(tx, GroupType.home_class, cls.id)}
    body = {"targets": [_target(GroupType.specialization, spec.id), _target(GroupType.home_class, cls.id),
                        _target(GroupType.specialization, spec.id)], "student_ids": list(a)[:2]}
    r = client.post(f"{URL}/preview", json=body, headers=as_(SEC))
    assert r.status_code == 200
    assert r.json()["count"] == len(a | b)
    assert tx.query(ClassMessage).count() == 0  # תצוגה מקדימה לא שומרת


def test_institution_is_all_active_students(client, as_, api, tx):
    r = client.post(f"{URL}/preview", json={"targets": [_target(GroupType.institution, None)]}, headers=as_(SEC))
    active = tx.query(Student).filter(Student.status == StudentStatus.active).count()
    assert r.json()["count"] == active


def test_picked_students_only_for_bulk_action(client, as_, api, tx):
    """"שליחת הודעה לנבחרות" (#448): רק student_ids, בלי קבוצות."""
    ids = [s.id for s in group_students(tx, GroupType.specialization, _spec(tx).id)][:3]
    r = client.post(URL, json=_msg(student_ids=ids), headers=as_(COORD))
    assert r.status_code == 200, r.text
    assert r.json()["total"] == len(ids)
    assert r.json()["picked_count"] == len(ids)


def test_graduate_or_unknown_student_is_400(client, as_, api, tx):
    st = tx.query(Student).filter(Student.status == StudentStatus.graduate).first()
    if st is not None:
        assert client.post(URL, json=_msg(student_ids=[st.id]), headers=as_(SEC)).status_code == 400
    assert client.post(URL, json=_msg(student_ids=[987654]), headers=as_(SEC)).status_code == 400


def test_validation(client, as_, api, tx):
    t = [_target(GroupType.specialization, _spec(tx).id)]
    assert client.post(URL, json=_msg(title=" ", targets=t), headers=as_(SEC)).status_code == 400
    assert client.post(URL, json=_msg(targets=[]), headers=as_(SEC)).status_code == 400  # אין נמענות
    assert client.post(URL, json=_msg(targets=[{"group_type": "zzz"}]), headers=as_(SEC)).status_code == 400
    # צינתוק בלי טקסט, או טקסט ארוך מהמגבלה
    assert client.post(URL, json=_msg(targets=t, call=True), headers=as_(SEC)).status_code == 400
    limit = app_settings.get("messages.call_max_chars")
    r = client.post(URL, json=_msg(targets=t, call=True, call_text="א" * (limit + 1)), headers=as_(SEC))
    assert r.status_code == 400


# ---------------- ערוצים ----------------

def test_bell_for_every_recipient_and_history(client, as_, api, tx):
    spec = _spec(tx)
    expected = {s.id for s in group_students(tx, GroupType.specialization, spec.id)}
    r = client.post(URL, json=_msg(targets=[_target(GroupType.specialization, spec.id)]), headers=as_(COORD))
    mid = r.json()["id"]
    notes = tx.query(Notification).filter_by(ref_type="class_message", ref_id=mid).all()
    assert {n.student_id for n in notes} == expected
    assert all("מרים דהן" in n.title and n.channel.value == "in_app" for n in notes)
    rows = tx.query(ClassMessageRecipient).filter_by(message_id=mid).all()
    assert all(x.email_status is None and x.call_status is None for x in rows)
    h = client.get(f"/api/history/class_message/{mid}", headers=as_(COORD))
    assert h.status_code == 200 and h.json()
    # מרכזת אחרת לא רואה את ההיסטוריה
    assert client.get(f"/api/history/class_message/{mid}", headers=as_(KODESH)).status_code == 403


def test_email_only_to_who_has_address(client, as_, api, tx):
    spec = _spec(tx)
    studs = group_students(tx, GroupType.specialization, spec.id)
    studs[0].email = "a@example.com"
    if len(studs) > 1:
        studs[1].email = None
        tx.query(User).filter(User.student_id == studs[1].id).update({"email": None})
    tx.flush()
    before = tx.query(EmailOutbox).count()
    r = client.post(URL, json=_msg(targets=[_target(GroupType.specialization, spec.id)], email=True), headers=as_(SEC))
    mid = r.json()["id"]
    by = {x.student_id: x for x in tx.query(ClassMessageRecipient).filter_by(message_id=mid)}
    assert by[studs[0].id].email_status == "sent"
    if len(studs) > 1:
        assert by[studs[1].id].email_status == "no_address"
    sent = sum(1 for x in by.values() if x.email_status == "sent")
    assert tx.query(EmailOutbox).count() - before == sent
    assert r.json()["email_sent"] == sent


def _send_with_call(client, as_, tx, who=SEC):
    spec = _spec(tx)
    studs = group_students(tx, GroupType.specialization, spec.id)
    studs[0].phone = "050-1112222"
    if len(studs) > 1:
        studs[1].phone = None
    tx.flush()
    r = client.post(URL, json=_msg(targets=[_target(GroupType.specialization, spec.id)], call=True,
                                   call_text="המבחן מחר בחדר 12"), headers=as_(who))
    assert r.status_code == 200, r.text
    return r.json()["id"], studs


def _at(h: int, m: int = 0) -> datetime:
    d = today()
    while d.weekday() in (4, 5):  # לא שישי ושבת, כדי שהבדיקה לא תהיה תלויה ביום ההרצה
        d += timedelta(days=1)
    return datetime.combine(d, datetime.min.time()).replace(hour=h, minute=m)


def test_call_planned_then_sent_only_in_window(client, as_, api, tx, fake):
    mid, studs = _send_with_call(client, as_, tx)
    by = {x.student_id: x for x in tx.query(ClassMessageRecipient).filter_by(message_id=mid)}
    assert by[studs[0].id].call_status == "planned"
    if len(studs) > 1:
        assert by[studs[1].id].call_status == "no_phone"
    assert fake.sent == []  # שום שיחה לא יוצאת ברגע השליחה
    # לפני תחילת החלון ואחרי סופו – ממתינות
    for t in (_at(6, 30), _at(21, 30)):
        with clock.frozen(t):
            out = svc.dispatch_calls(tx)
        assert out["sent"] == 0 and out["waiting"] >= 1
    with clock.frozen(_at(10)):
        out = svc.dispatch_calls(tx)
    assert out["sent"] >= 1
    tx.refresh(by[studs[0].id])
    assert by[studs[0].id].call_status == "sent"
    assert any(p == "050-1112222" and "המבחן מחר בחדר 12" in text for p, text in fake.sent)
    # אידמפוטנטית: ריצה נוספת לא שולחת שוב
    n = len(fake.sent)
    with clock.frozen(_at(10, 5)):
        svc.dispatch_calls(tx)
    assert len(fake.sent) == n


def test_call_waits_on_rest_time(client, as_, api, tx, fake, monkeypatch):
    from app.services import voice_calls
    mid, _ = _send_with_call(client, as_, tx)
    monkeypatch.setattr(voice_calls, "is_rest_time", lambda db, at=None: True)
    with clock.frozen(_at(10)):
        out = svc.dispatch_calls(tx)
    assert out["sent"] == 0 and out["waiting"] >= 1 and fake.sent == []


def test_call_respects_daily_limit(client, as_, api, tx, fake, monkeypatch):
    _send_with_call(client, as_, tx)
    real = app_settings.get
    monkeypatch.setattr(app_settings, "get", lambda k, db=None: 0 if k == "voice.daily_limit" else real(k, db))
    with clock.frozen(_at(10)):
        out = svc.dispatch_calls(tx)
    assert out["sent"] == 0 and out["over_limit"] >= 1


def test_dispatch_job_is_registered():
    assert "class_messages.dispatch_calls" in jobs._registry


# ---------------- מי ראתה ----------------

def test_seen_follows_bell_read(client, as_, api, tx):
    spec = _spec(tx)
    r = client.post(URL, json=_msg(targets=[_target(GroupType.specialization, spec.id)]), headers=as_(COORD))
    mid, total = r.json()["id"], r.json()["total"]
    assert r.json()["seen"] == 0
    n = tx.query(Notification).filter_by(ref_type="class_message", ref_id=mid).order_by(Notification.id).first()
    n.read = True
    tx.flush()
    d = client.get(f"{URL}/{mid}", headers=as_(COORD)).json()
    assert d["seen"] == 1 and d["total"] == total
    seen_rows = [x for x in d["recipients"] if x["seen"]]
    assert [x["student_id"] for x in seen_rows] == [n.student_id]
    assert d["recipients"][-1]["seen"] is True  # מי שעוד לא ראתה – ראשונות
    lst = client.get(URL, headers=as_(COORD)).json()
    assert lst[0]["id"] == mid and lst[0]["seen"] == 1
    # "ההודעות ששלחתי" – רק של השולחת
    assert all(m["id"] != mid for m in client.get(URL, headers=as_(SEC)).json())


def test_student_reads_in_bell_counts_as_seen(client, as_, api, tx):
    """תלמידת הדמו קוראת את ההתראה בפעמון שלה ← נספרת כמי שראתה."""
    me = _user(tx, STUDENT)
    r = client.post(URL, json=_msg(student_ids=[me.student_id]), headers=as_(SEC))
    mid = r.json()["id"]
    n = tx.query(Notification).filter_by(ref_type="class_message", ref_id=mid).one()
    assert client.post(f"/api/me/notifications/{n.id}/read", headers=as_(STUDENT)).status_code == 200
    assert client.get(f"{URL}/{mid}", headers=as_(SEC)).json()["seen"] == 1
