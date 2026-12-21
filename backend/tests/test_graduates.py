"""בוגרות ותעודה (G1 #164, עסקי §7.1.9, §7.2.5): מעבר מרוכז, פרטי קשר, רישום להשלמה, תזכורת חצי-שנתית ותעודה.

כולל את בדיקות השחזור של סריקה 7ב (ממצאים 1–5 ו-7).
"""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.clock import today
from app.db import SessionLocal
from app.main import app
from app.models import (
    CallPref, Debt, Event, EventParticipant, EventStatus, GradReminder, GradReminderRecipient, GradStatus, History, MRStatus,
    Notification, Student, StudentStatus, VoiceCallItem,
)
from app.services import graduates as grads
from app.services import makeup as mk
from app.services import makeup_placement as placement
from app.services.makeup import OPEN_DEBT
from tests.conftest import login
from tests.test_makeup_entities import _fresh_duty, _placed, _session, _user

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)
ALLOWED = {SEC, SUPER}


@pytest.fixture()
def tx(db):
    yield db
    db.rollback()


def _active_without_open_debts(db) -> Student:
    for s in db.query(Student).filter(Student.status == StudentStatus.active).order_by(Student.id):
        if not db.query(Debt).filter(Debt.student_id == s.id, Debt.status.in_(list(OPEN_DEBT))).count():
            return s
    raise AssertionError("אין תלמידה פעילה בלי חובות פתוחות")


def _close_all(tx, st):
    for d in tx.query(Debt).filter(Debt.student_id == st.id, Debt.status.in_(list(OPEN_DEBT))).all():
        mk.close_manually(tx, d, mk.subject_coordinator(tx, d), "פטור", "exemption")


def _grad(db) -> Student:
    return db.query(Student).filter(Student.status == StudentStatus.graduate).order_by(Student.id).first()


# ---------------- 044: מעבר מרוכז ----------------

def test_transition_locks_and_records(tx):
    d = _fresh_duty(tx)
    st = d.student
    assert st.status == StudentStatus.active
    n = grads.make_graduates(tx, [st], _user(tx, "sara"))
    assert n == 1
    assert st.status == StudentStatus.graduate and st.grad_status == GradStatus.no_cert and st.grad_since == today()
    assert tx.query(History).filter_by(entity_type="student", entity_id=st.id, action="מעבר לסטטוס בוגרת").count()


def test_transition_keeps_active_placement_and_plans_call_day_before(tx):
    """תלמידה עם שיבוץ פעיל שעוברת לבוגרת: השיבוץ נשאר, ונוסף צינתוק יום לפני (עסקי §7.2.5 #2–3)."""
    d, mr, sec = _placed(tx)
    mr.call_pref = CallPref.none
    mk.cancel_calls_for(tx, mr)  # בלי צינתוק לפני המעבר (call_pref "בלי תזכורת")
    tx.flush()
    grads.make_graduates(tx, [d.student], sec)
    assert mr.status == MRStatus.placed and mr.slot_id is not None
    assert tx.query(VoiceCallItem).filter_by(request_id=mr.id, cancelled=False).count() == 1


# ממצא 1
def test_scan7b_graduate_without_open_debts_waits_for_certificate(tx):
    s = _active_without_open_debts(tx)
    grads.make_graduates(tx, [s], _user(tx, "sara"))
    assert s.grad_status == GradStatus.waiting_cert
    assert tx.query(Notification).filter_by(kind="grad_done").filter(
        Notification.title.contains(s.full_name)).count()


# ממצא 2
def test_scan7b_make_graduates_counts_only_transitioned(tx):
    already = _grad(tx)
    new = _active_without_open_debts(tx)
    assert grads.make_graduates(tx, [already, new], _user(tx, "sara")) == 1


# ---------------- פרטי קשר ----------------

def test_patch_graduate_contact_partial_and_history():
    c = TestClient(app)
    with SessionLocal() as s:
        g = _grad(s)
        gid, phone, email, stop = g.id, g.phone, g.email, g.stop_reminders
    try:
        r = c.patch(f"/api/graduates/{gid}", json={"phone": " 050-1112233 "}, headers=login(c, SEC))
        assert r.status_code == 200, r.text
        assert r.json()["phone"] == "050-1112233" and r.json()["email"] == email
        r = c.patch(f"/api/graduates/{gid}", json={"stop_reminders": True}, headers=login(c, SEC))
        assert r.json()["stop_reminders"] is True
        with SessionLocal() as s:
            assert s.query(History).filter_by(entity_type="student", entity_id=gid,
                                              action="עריכת פרטי בוגרת").count() >= 2
    finally:
        with SessionLocal() as s:
            g = s.get(Student, gid)
            g.phone, g.email, g.stop_reminders = phone, email, stop
            s.commit()


def test_patch_active_student_is_404():
    c = TestClient(app)
    with SessionLocal() as s:
        sid = s.query(Student).filter(Student.status == StudentStatus.active).first().id
    assert c.patch(f"/api/graduates/{sid}", json={"phone": "050-1234567"}, headers=login(c, SEC)).status_code == 404


# ---------------- 045: רישום להשלמה ----------------

def test_graduate_registration_end_to_end(tx):
    """המזכירות פותחת, המרכזת מאשרת זכאות, המזכירות משבצת בפעולה אחת. ההודעה לבוגרת בכל הערוצים."""
    d = _fresh_duty(tx)
    st = d.student
    sec = _user(tx, "sara")
    grads.make_graduates(tx, [st], sec)
    mr = mk.open_requests(tx, [d], sec)[0]
    mk.decide_eligibility(tx, [mr], mk.subject_coordinator(tx, d), True, None)
    assert mr.status == MRStatus.awaiting_session_choice
    s = _session(tx)
    s.events = [d.event]
    tx.flush()
    placement.pick(tx, mr, s, sec)
    assert mr.status == MRStatus.placed
    assert tx.query(VoiceCallItem).filter_by(request_id=mr.id, cancelled=False).count() == 1


def test_assign_unknown_request_is_400():
    c = TestClient(app, raise_server_exceptions=False)
    with SessionLocal() as s:
        gid = _grad(s).id
    r = c.post(f"/api/graduates/{gid}/assign", json={"request_id": 999999, "slot_id": 1}, headers=login(c, SEC))
    assert r.status_code == 400


def test_graduate_debts_list():
    c = TestClient(app)
    with SessionLocal() as s:
        g = _grad(s)
        n = s.query(Debt).filter(Debt.student_id == g.id).count()
    r = c.get(f"/api/graduates/{g.id}/debts", headers=login(c, SEC))
    assert r.status_code == 200 and len(r.json()) == n


# ---------------- 046: תזכורת חצי-שנתית ----------------

def test_reminder_message_has_remaining_count_and_all_channels(tx, monkeypatch):
    g = _grad(tx)
    g.grad_status, g.stop_reminders = GradStatus.no_cert, False
    rem = GradReminder(date=today() + timedelta(days=403))
    tx.add(rem)
    tx.flush()
    rem.recipients.append(GradReminderRecipient(student_id=g.id))
    tx.flush()
    sent = []
    monkeypatch.setattr(grads, "notify", lambda db, to, kind, title, body=None, channels=(), **k:
                        sent.append((to.id, kind, body, channels)))
    assert grads.send_grad_reminder(tx, rem) == 1
    (sid, kind, body, channels), = sent
    assert sid == g.id and kind == "grad_reminder"
    left = grads.remaining_debts(tx, g.id)
    assert ("נותרה לך השלמה אחת" if left == 1 else f"נותרו לך {left} השלמות") in body
    assert set(channels) == {"email", "call"}
    assert rem.status == "sent"


def test_semiannual_task_is_separate_and_sends_due_reminder(tx, monkeypatch):
    """#413: `graduates.semiannual` (טכנולוגי §6) מכינה ושולחת; `lifecycle.run_daily` כבר לא נוגעת בתזכורת."""
    import inspect

    from app.services import lifecycle
    src = inspect.getsource(lifecycle.run_daily)
    assert "send_grad_reminder" not in src and "prepare_grad_reminders" not in src
    g = _grad(tx)
    g.grad_status, g.stop_reminders = GradStatus.no_cert, False
    rem = GradReminder(date=today())
    tx.add(rem)
    tx.flush()
    rem.recipients.append(GradReminderRecipient(student_id=g.id))
    tx.flush()
    sent = []
    monkeypatch.setattr(grads, "notify", lambda db, to, kind, *a, **k: sent.append((to.id, kind)))
    monkeypatch.setattr(grads, "prepare_grad_reminders", lambda db: None)
    first = grads.run_semiannual(tx)
    assert first["sent"] >= 1
    assert (g.id, "grad_reminder") in sent and rem.status == "sent"
    sent.clear()
    tx.flush()  # המשימה עושה commit בתשתית; כאן אין, והסשן בלי autoflush
    assert grads.run_semiannual(tx)["sent"] == 0 and sent == []  # אידמפוטנטית


# ממצא 3
def test_scan7b_grad_reminder_skips_who_finished_after_preparation(tx, monkeypatch):
    grad = _grad(tx)
    rem = GradReminder(date=today() + timedelta(days=400))
    tx.add(rem)
    tx.flush()
    rem.recipients.append(GradReminderRecipient(student_id=grad.id))
    tx.flush()
    grad.grad_status = GradStatus.got_cert
    tx.flush()
    sent_to = []
    monkeypatch.setattr(grads, "notify", lambda db, to, kind, *a, **k: sent_to.append((to.id, kind)))
    grads.send_grad_reminder(tx, rem)
    assert (grad.id, "grad_reminder") not in sent_to


def test_scan7b_grad_reminder_respects_stop_reminders_set_after_preparation(tx, monkeypatch):
    grad = _grad(tx)
    rem = GradReminder(date=today() + timedelta(days=401))
    tx.add(rem)
    tx.flush()
    rem.recipients.append(GradReminderRecipient(student_id=grad.id))
    grad.stop_reminders = True
    tx.flush()
    sent_to = []
    monkeypatch.setattr(grads, "notify", lambda db, to, kind, *a, **k: sent_to.append((to.id, kind)))
    grads.send_grad_reminder(tx, rem)
    assert sent_to == []


# ממצא 4
@pytest.mark.parametrize("path", [
    "/api/graduates/999999/certificate",
    "/api/graduates/reminders/recipients/999999/toggle",
    "/api/graduates/reminders/999999/send-now",
])
def test_scan7b_graduate_endpoints_missing_id_not_500(path):
    c = TestClient(app, raise_server_exceptions=False)
    r = c.post(path, headers=login(c, SEC))
    assert r.status_code == 404, (r.status_code, r.text[:200])


# ממצא 5
def test_scan7b_toggle_recipient_of_sent_reminder_blocked():
    with SessionLocal() as s:
        grad = _grad(s)
        rem = GradReminder(date=today() + timedelta(days=402), status="sent")
        s.add(rem)
        s.flush()
        x = GradReminderRecipient(reminder_id=rem.id, student_id=grad.id)
        s.add(x)
        s.commit()
        rid, xid = rem.id, x.id
    try:
        c = TestClient(app, raise_server_exceptions=False)
        r = c.post(f"/api/graduates/reminders/recipients/{xid}/toggle", headers=login(c, SEC))
        assert r.status_code == 400, r.text[:200]
    finally:
        with SessionLocal() as s:
            s.query(GradReminderRecipient).filter_by(reminder_id=rid).delete()
            s.query(GradReminder).filter_by(id=rid).delete()
            s.commit()


def test_toggle_prepared_reminder_records_history(tx):
    grad = _grad(tx)
    rem = GradReminder(date=today() + timedelta(days=404))
    tx.add(rem)
    tx.flush()
    x = GradReminderRecipient(reminder_id=rem.id, student_id=grad.id)
    tx.add(x)
    tx.flush()
    sec = _user(tx, "sara")
    grads.toggle_recipient(tx, x, sec)
    tx.flush()
    assert x.removed and x.removed_by_id == sec.id
    assert tx.query(History).filter(History.entity_type == "student", History.entity_id == grad.id,
                                    History.action.like("הוסרה מהתזכורת%")).count() == 1
    grads.toggle_recipient(tx, x, sec)
    assert not x.removed and x.removed_by_id is None


# ---------------- 047: תעודה ----------------

def test_last_duty_closed_moves_to_waiting_cert(tx):
    d = _fresh_duty(tx)
    st = d.student
    grads.make_graduates(tx, [st], _user(tx, "sara"))
    assert st.grad_status == GradStatus.no_cert
    _close_all(tx, st)
    assert st.grad_status == GradStatus.waiting_cert


def test_certificate_requires_waiting_and_no_open_debts(tx):
    from fastapi import HTTPException
    d = _fresh_duty(tx)
    st = d.student
    sec = _user(tx, "sara")
    grads.make_graduates(tx, [st], sec)
    with pytest.raises(HTTPException):
        grads.give_certificate(tx, st, sec)  # עדיין ללא תעודה
    st.grad_status = GradStatus.waiting_cert  # מצב שגוי: ממתינה אבל עם חובה פתוחה
    with pytest.raises(HTTPException):
        grads.give_certificate(tx, st, sec)
    _close_all(tx, st)
    grads.give_certificate(tx, st, sec)
    assert st.grad_status == GradStatus.got_cert and st.grad_cert_date == today()


# ממצא 7
def test_scan7b_new_duty_for_waiting_cert_graduate_reverts_status(tx):
    d = _fresh_duty(tx)
    st = d.student
    _close_all(tx, st)
    st.status, st.grad_status = StudentStatus.graduate, GradStatus.waiting_cert
    tx.flush()
    taken = {x.event_id for x in tx.query(Debt).filter(Debt.student_id == st.id)}
    ev = (tx.query(Event).join(EventParticipant, EventParticipant.event_id == Event.id)
          .filter(EventParticipant.student_id == st.id, Event.status == EventStatus.published,
                  Event.subject_id.isnot(None), Event.id.notin_(taken)).first())
    if ev is None:
        pytest.skip("אין מבחן נוסף לתלמידה")
    nd = mk.create_debt(tx, st, ev, mk.DebtReason.absent, _user(tx, "sara"))
    assert nd is not None
    assert st.grad_status == GradStatus.no_cert


# ---------------- הרשאות לכל תפקיד ----------------

@pytest.mark.parametrize("username", ALL)
def test_graduate_endpoints_roles(username):
    c = TestClient(app, raise_server_exceptions=False)
    with SessionLocal() as s:
        gid = _grad(s).id
    h = login(c, username)
    calls = [
        ("get", f"/api/graduates/{gid}/debts", None),
        ("patch", f"/api/graduates/{gid}", {}),
        ("post", "/api/graduates/transition", {"ids": []}),
        ("post", "/api/graduates/999999/certificate", None),
        ("post", "/api/graduates/reminders/recipients/999999/toggle", None),
        ("post", "/api/graduates/reminders/999999/send-now", None),
        ("post", f"/api/graduates/{gid}/assign", {"request_id": 999999, "slot_id": 1}),
    ]
    for method, path, body in calls:
        r = getattr(c, method)(path, headers=h, **({"json": body} if body is not None else {}))
        if username in ALLOWED:
            assert r.status_code in (200, 400, 404), (path, r.status_code, r.text[:200])
        else:
            assert r.status_code == 403, (username, path, r.status_code)
    assert c.get(f"/api/graduates/{gid}/debts").status_code == 401
