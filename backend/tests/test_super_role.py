"""תפקיד-על (R1 #201; open-questions ט7, ט32): אישור במקום מרכזת, צפייה בכל המוסד, וניהול המערכת."""
import importlib.util
from datetime import datetime, time, timedelta
from pathlib import Path

import pytest

from app.clock import now, today
from app.models import (
    AttStatus, DebtStatus, Event, EventParticipant, EventStatus, History, MakeupRequest, MakeupSlot, MRStatus,
    Notification, PostponeRequest, PostponeStatus, RequestStatus, SlotChangeRequest, SlotStatus, Student, Subject, User,
)
from app.services import after_exam as ae
from app.services import makeup_placement as placement
from app.services import super_role as svc
from app.services.school_calendar import SchoolDays
from tests.test_approvals import _day, _request, no_availability  # noqa: F401

SUPER, SEC, COORD, STUDENT = "leah", "sara", "miriam", "talmida"
URL = "/api/super/requests"


def _user(db, name) -> User:
    return db.query(User).filter_by(username=name).one()


def _approve(client, as_, type_, id_, reason="המרכזת לא זמינה", who=SUPER, approve=True):
    return client.post(f"{URL}/decide", headers=as_(who), json={"type": type_, "id": id_, "approve": approve, "reason": reason})


def _listed(client, as_, type_, id_, who=SUPER):
    return next((r for r in client.get(URL, headers=as_(who)).json() if (r["type"], r["id"]) == (type_, id_)), None)


def _history(db, entity, id_) -> History:
    return (db.query(History).filter_by(entity_type=entity, entity_id=id_, action="אישור של תפקיד-על במקום המרכזת")
            .order_by(History.id.desc()).first())


def _note(db, who, since) -> Notification | None:
    return (db.query(Notification).filter(Notification.user_id == _user(db, who).id, Notification.id > since,
                                          Notification.kind == "decided_by_super_role").first())


def _last_note(db) -> int:
    return db.query(Notification.id).order_by(Notification.id.desc()).limit(1).scalar() or 0


# ---------------- אישור התנגשות ----------------

def test_regular_request_within_response_time_is_403(client, as_, db, no_availability):  # noqa: F811
    req, _ = _request(client, as_, db, _day(db))
    row = _listed(client, as_, "approval", req.id)
    assert row and not row["can_decide"] and not row["late"] and not row["urgent"]
    r = _approve(client, as_, "approval", req.id)
    assert r.status_code == 403 and "לא ענתה" in r.text
    db.expire_all()
    assert req.status == RequestStatus.pending


def test_urgent_request_is_approved_with_reason_history_and_notice(client, as_, db, no_availability):  # noqa: F811
    req, eid = _request(client, as_, db, _day(db), urgent=True)
    assert _listed(client, as_, "approval", req.id)["can_decide"]
    for empty in ("", "   ", None):
        assert _approve(client, as_, "approval", req.id, reason=empty).status_code == 400
    since = _last_note(db)
    r = _approve(client, as_, "approval", req.id, reason="דחוף מאוד")
    assert r.status_code == 200 and r.json()["status"] == "approved"
    db.expire_all()
    assert req.status == RequestStatus.approved and db.get(Event, eid).status == EventStatus.published
    h = _history(db, "approval", req.id)
    assert h.actor_id == _user(db, SUPER).id and h.reason == "דחוף מאוד"
    n = _note(db, COORD, since)
    assert n and "דחוף מאוד" in n.body
    assert _listed(client, as_, "approval", req.id) is None
    assert _approve(client, as_, "approval", req.id).status_code == 409


def test_approve_that_turned_stale_is_reported_as_cancelled_not_approved(client, as_, db, no_availability):  # noqa: F811
    """FIX27 (החלטות 502, 801, 803, 1001): בזמן ההמתנה נוצרה התנגשות חדשה, והבדיקה החוזרת מבטלת את הבקשה.
    התשובה אומרת שהבקשה בוטלה, אין "אישור של תפקיד-על" בהיסטוריה, והמרכזת לא מקבלת "אישרה במקומך"."""
    from tests.test_approvals import _body
    d = _day(db)
    req, eid = _request(client, as_, db, d, urgent=True)
    b = _body(db, "dvora", d)
    other = Event(type="internal_exam", title="התנגשות חדשה בזמן ההמתנה", subject_id=b["subject_id"],
                  group_type="specialization", group_id=b["group_id"], date=d, time=time(9, 0),
                  owner_id=_user(db, "dvora").id, status=EventStatus.published, postponable=True)
    db.add(other)
    db.flush()
    for p in db.get(Event, eid).participants:
        db.add(EventParticipant(event_id=other.id, student_id=p.student_id))
    db.commit()
    since = _last_note(db)
    try:
        r = _approve(client, as_, "approval", req.id, reason="דחוף")
        assert r.status_code == 200
        assert r.json()["status"] == "cancelled" and r.json()["reason"]
        db.expire_all()
        assert req.status == RequestStatus.cancelled
        assert db.get(Event, eid).status != EventStatus.published
        assert _history(db, "approval", req.id) is None
        assert _note(db, COORD, since) is None
        # המבקשת והמרכזת יודעות שהבקשה בוטלה (החלטה 502), ובהיסטוריה נרשם שתפקיד-על ניסתה לאשר ולא אושר
        assert db.query(Notification).filter(Notification.id > since, Notification.kind == "approval_cancelled",
                                             Notification.user_id == _user(db, COORD).id).count()
        assert db.query(History).filter_by(entity_type="approval", entity_id=req.id, action=svc.NOT_APPROVED,
                                           actor_id=_user(db, SUPER).id).count() == 1
    finally:
        db.query(EventParticipant).filter_by(event_id=other.id).delete()
        db.delete(db.get(Event, other.id))
        db.commit()


def test_regular_request_after_the_coordinator_did_not_answer(client, as_, db, no_availability):  # noqa: F811
    req, _ = _request(client, as_, db, _day(db))
    req.reminder_at = now() - timedelta(minutes=1)  # אמצע זמן התגובה עבר, והבקשה עוד לא פקעה
    db.commit()
    assert req.due_at > now()
    assert _listed(client, as_, "approval", req.id)["late"]
    assert _approve(client, as_, "approval", req.id).status_code == 200
    db.expire_all()
    assert req.status == RequestStatus.approved


def test_cannot_approve_her_own_request(client, as_, db, no_availability):  # noqa: F811
    req, _ = _request(client, as_, db, _day(db), urgent=True)
    u = _user(db, "chana")
    u.roles = ["coordinator", "super_role"]
    db.commit()
    try:
        assert _listed(client, as_, "approval", req.id, who="chana")["can_decide"] is False
        assert _approve(client, as_, "approval", req.id, who="chana").status_code == 403
    finally:
        u.roles = ["coordinator"]
        db.commit()


def test_reject_clash_request(client, as_, db, no_availability):  # noqa: F811
    req, eid = _request(client, as_, db, _day(db), urgent=True)
    assert _approve(client, as_, "approval", req.id, reason=" ", approve=False).status_code == 400
    since = _last_note(db)
    assert _approve(client, as_, "approval", req.id, reason="לא מתאים", approve=False).status_code == 200
    db.expire_all()
    assert req.status == RequestStatus.rejected and db.get(Event, eid).status == EventStatus.rejected
    h = db.query(History).filter_by(entity_type="approval", entity_id=req.id, action="דחייה של תפקיד-על במקום המרכזת").one()
    assert h.actor_id == _user(db, SUPER).id and h.reason == "לא מתאים"
    assert "לא מתאים" in _note(db, COORD, since).body


# ---------------- דחייה, השלמה והחלפת יום ----------------

@pytest.fixture()
def tx(db):
    yield db
    db.rollback()


def _exam(db, days) -> tuple[Event, Student]:
    subj = db.query(Subject).filter_by(coordinator_id=_user(db, COORD).id).order_by(Subject.id).first()
    day = SchoolDays(db).add(today(), days) if days >= 0 else today() + timedelta(days=days)
    e = Event(type="internal_exam", title="מבחן תפקיד-על", subject_id=subj.id, group_type="specialization",
              group_id=subj.specialization_id, date=day, time=time(9, 0), owner_id=_user(db, COORD).id,
              status=EventStatus.published, postponable=True)
    st = _user(db, STUDENT).student
    db.add(e)
    db.flush()
    db.add(EventParticipant(event_id=e.id, student_id=st.id))
    db.flush()
    db.refresh(e)
    return e, st


def _postpone(db, days, created: datetime | None = None) -> PostponeRequest:
    e, st = _exam(db, days)
    r = PostponeRequest(student_id=st.id, event_id=e.id, reason="מחלה", created_at=created or now())
    db.add(r)
    db.flush()
    db.refresh(r)
    return r


def _code(fn) -> int:
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ex:
        fn()
    return ex.value.status_code


def test_postpone_urgent_late_and_too_early(tx):
    actor = _user(tx, SUPER)
    early = _postpone(tx, 30)
    assert _code(lambda: svc.decide(tx, "postpone", early.id, actor, True, "סיבה")) == 403
    for r in (_postpone(tx, 1), _postpone(tx, 31, created=now() - timedelta(days=40))):
        assert _code(lambda r=r: svc.decide(tx, "postpone", r.id, actor, True, " ")) == 400
        since = _last_note(tx)
        svc.decide(tx, "postpone", r.id, actor, True, "סיבה פנימית")
        tx.flush()
        assert r.status == PostponeStatus.approved and r.decided_by_id == actor.id
        assert r.decision_note is None  # התלמידה לא רואה את הסיבה
        assert _history(tx, "postpone", r.id).reason == "סיבה פנימית"
        assert _note(tx, COORD, since)


def _makeup(db, slot_days: int) -> MakeupRequest:
    e, st = _exam(db, -3)
    ae.set_attendance(db, e, st.id, AttStatus.absent, _user(db, COORD), "manual")
    db.flush()
    from app.models import Debt
    debt = db.query(Debt).filter_by(event_id=e.id, student_id=st.id).one()
    slot = MakeupSlot(date=SchoolDays(db).add(today(), slot_days), time=time(10, 0), status=SlotStatus.published)
    db.add(slot)
    db.flush()
    return placement._new_request(db, debt, MRStatus.awaiting_eligibility, _user(db, STUDENT), slot=slot, reason="מחלה")


def test_makeup_request_and_day_change(tx):
    actor = _user(tx, SUPER)
    assert _code(lambda: svc.decide(tx, "eligibility", _makeup(tx, 30).id, actor, True, "סיבה")) == 403
    # FIX54: בקשה ליום שמחר כבר פגה ואי אפשר לאשר, ובקשה ליום שבעוד יומיים לא דחופה. לכן בקשה שהמרכזת
    # לא ענתה עליה בזמן (נפתחה לפני שבוע)
    mr = _makeup(tx, 2)
    mr.created_at = now() - timedelta(days=7)
    tx.flush()
    since = _last_note(tx)
    svc.decide(tx, "eligibility", mr.id, actor, True, "סיבה פנימית")
    tx.flush()
    assert mr.status == MRStatus.placed and mr.eligibility_by_id == actor.id and mr.eligibility_note is None
    assert _history(tx, "makeup_request", mr.id) and _note(tx, COORD, since)
    cr = SlotChangeRequest(request_id=mr.id, kind="cancel", reason="נסיעה", created_at=now() - timedelta(days=7))
    tx.add(cr)
    tx.flush()
    tx.refresh(cr)
    svc.decide(tx, "makeup_change", cr.id, actor, True, "סיבה")
    tx.flush()
    assert cr.status == "approved" and mr.status == MRStatus.cancelled and mr.debt.status == DebtStatus.open


def test_reject_student_requests_and_the_student_sees_only_the_decision(tx):
    actor, st = _user(tx, SUPER), _user(tx, STUDENT)
    secret = "סיבה סודית"
    since = _last_note(tx)
    r, mr = _postpone(tx, 1), _makeup(tx, 1)
    svc.decide(tx, "postpone", r.id, actor, False, secret)
    svc.decide(tx, "eligibility", mr.id, actor, False, secret)
    tx.flush()
    assert r.status == PostponeStatus.rejected and r.decision_note is None
    assert mr.status == MRStatus.eligibility_rejected and mr.eligibility_note is None
    notes = tx.query(Notification).filter(Notification.user_id == st.id, Notification.id > since).all()
    assert {"postpone_decision", "eligibility"} <= {n.kind for n in notes}
    assert all(secret not in f"{n.title} {n.body}" for n in notes)
    assert secret in _note(tx, COORD, since).body


def test_unknown_request_is_404(tx):
    assert _code(lambda: svc.decide(tx, "postpone", 10 ** 8, _user(tx, SUPER), True, "סיבה")) == 404


# ---------------- הרשאות ----------------

@pytest.mark.parametrize("who,code", [(STUDENT, 403), (COORD, 403), ("bracha", 403), (SEC, 403), ("rivka", 404), (SUPER, 404)])
def test_only_super_role_approves(client, as_, who, code):
    assert _approve(client, as_, "approval", 10 ** 8, who=who).status_code == code


def test_super_role_sees_everything_but_is_not_a_secretary(client, as_, db):
    h = as_(SUPER)
    all_debts = client.get("/api/debts?status=all", headers=as_(SEC)).json()
    assert len(client.get("/api/debts?status=all", headers=h).json()) == len(all_debts)
    assert client.get("/api/home/secretary", headers=h).status_code == 403
    assert client.get("/api/imports/queue", headers=h).status_code == 403
    assert client.get("/api/settings", headers=h).status_code == 200


def test_old_roles_cannot_be_assigned(client, as_, db):
    u = _user(db, "dvora")
    body = {"username": u.username, "full_name": u.full_name, "phone": u.phone, "email": u.email,
            "roles": ["coordinator", "super_secretary", "management"], "specialization_ids": [s.id for s in u.specializations]}
    r = client.put(f"/api/admin/users/{u.id}", headers=as_(SUPER), json=body)
    assert r.status_code == 200 and r.json()["roles"] == ["coordinator"]


# ---------------- המרת משתמשות קיימות ----------------

def test_migration_maps_old_roles(monkeypatch):
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "f1a201c0de01_super_role_quiz_result.py"
    spec = importlib.util.spec_from_file_location("r1_migration", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    maps = []
    monkeypatch.setattr(m, "_map_roles", maps.append)
    sql = []
    monkeypatch.setattr(m, "op", type("Op", (), {
        "execute": lambda self, q: sql.append(q), "__getattr__": lambda self, n: lambda *a, **k: None})())
    m.upgrade()
    m.downgrade()
    assert any("active = false" in q and "management" in q for q in sql)
    up, down = maps
    assert up(["super_secretary"]) == ["super_role", "secretary"]
    assert up(["coordinator", "management"]) == ["coordinator"]
    assert up(["management"]) == [] and up(["student"]) == ["student"]
    assert down(["super_role", "secretary"]) == ["super_secretary", "secretary"]
