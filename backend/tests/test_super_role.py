"""#201: תפקיד-על (open-questions ט7, ט32; docs/permissions-spec.md).

בעלת תפקיד-על מאשרת או דוחה במקום מרכזת – אישור התנגשות, בקשת דחייה וזכאות להשלמה – רק כשהבקשה דחופה או
כשהמרכזת לא ענתה בזמן (אחרת 403). סיבה חובה (400). המרכזת מקבלת הודעה, וההחלטה נרשמת בהיסטוריה בשם בעלת
התפקיד. התלמידה רואה רק את ההחלטה. לא על בקשה שהיא עצמה הגישה.

משתמשות הדמו: hanhala – תפקיד-על בלבד; rivka – מזכירה ותפקיד-על (לשעבר מזכירת-על).
"""
import itertools
from datetime import time, timedelta

import pytest

from app import clock
from app.clock import today
from app.models import (
    ApprovalRequest, Availability, Event, EventParticipant, EventStatus, EventType, GroupType, History, MRStatus,
    MakeupRequest, Notification, PostponeRequest, PostponeStatus, RequestStatus, Role, Subject, User,
)
from app.security import has_role
from app.services import makeup as mk
from app.services import makeup_requests as mr_svc
from app.services.school_calendar import SchoolDays

SUPER = "hanhala"
_counter = itertools.count(1)


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


@pytest.fixture()
def no_availability(db):
    db.query(Availability).delete()
    db.commit()
    yield
    db.query(Availability).delete()
    db.commit()


def _last_note(db, user: User, kind: str) -> Notification | None:
    return (db.query(Notification).filter_by(user_id=user.id, kind=kind).order_by(Notification.id.desc()).first())


def _history(db, etype: str, eid: int) -> list[History]:
    db.expire_all()
    return db.query(History).filter_by(entity_type=etype, entity_id=eid).order_by(History.id).all()


# ---------------- התפקידים ----------------

def test_roles_are_student_secretary_coordinator_and_super_role():
    assert {r.value for r in Role} == {"student", "secretary", "coordinator", "super_role"}


def test_super_role_alone_is_not_a_secretary(db, client, as_):
    hanhala = _user(db, SUPER)
    assert hanhala.roles == ["super_role"] and not has_role(hanhala, Role.secretary)
    assert client.get("/api/home/secretary", headers=as_(SUPER)).status_code == 403
    assert client.get("/api/admin/users", headers=as_(SUPER)).status_code == 200
    assert client.get("/api/settings", headers=as_(SUPER)).status_code == 200


# ---------------- אישור התנגשות ----------------

def _approval_request(client, as_, db, *, urgent: bool) -> ApprovalRequest:
    """מרים מפרסמת מבחן, וחנה מבקשת אישור על מבחן מחשבים באותו יום (כמו ב-test_approvals.py)."""
    d = SchoolDays(db).add(today(), 700 + 2 * next(_counter))
    out = {}
    for who, (subject_name, spec_name), extra in (
            ("miriam", ("דידקטיקה בחינוך המיוחד", "חינוך מיוחד"), {}),
            ("chana", ("מבני נתונים", "מחשבים"), {"send_request": True, "urgent": urgent})):
        subj = db.query(Subject).filter_by(name=subject_name).one()
        from app.models import Specialization
        spec = db.query(Specialization).filter_by(name=spec_name).one()
        body = {"type": "internal_exam", "title": f"R1 – {subject_name} {d.isoformat()}", "subject_id": subj.id,
                "group_type": "specialization", "group_id": spec.id, "date": d.isoformat(), "time": "09:00",
                "blocked_before": 0, "fixed": False, "postponable": True, "confirm_load": True, **extra}
        r = client.post("/api/events", headers=as_(who), json=body)
        assert r.status_code == 200, r.text
        out = r.json()
    assert out["status"] == "pending_approval", out
    db.expire_all()
    return db.get(ApprovalRequest, out["request_id"])


def test_super_role_cannot_decide_a_regular_request_in_time(client, as_, db, no_availability):
    req = _approval_request(client, as_, db, urgent=False)
    r = client.post(f"/api/approvals/{req.id}/vote", headers=as_(SUPER), json={"decision": "approved", "note": "x"})
    assert r.status_code == 403, r.text
    assert req.id not in [x["id"] for x in client.get("/api/approvals/pending", headers=as_(SUPER)).json()]
    view = client.get(f"/api/approvals/{req.id}", headers=as_(SUPER)).json()
    assert view["can_vote"] is False  # רואה (כל המוסד), אבל לא מחליטה


def test_super_role_approves_urgent_request_with_reason_coordinator_notified_and_logged(client, as_, db,
                                                                                       no_availability):
    req = _approval_request(client, as_, db, urgent=True)
    url = f"/api/approvals/{req.id}/vote"
    assert req.id in [x["id"] for x in client.get("/api/approvals/pending", headers=as_(SUPER)).json()]
    view = client.get(f"/api/approvals/{req.id}", headers=as_(SUPER)).json()
    assert view["can_vote"] is True and view["by_super_role"] is True
    r = client.post(url, headers=as_(SUPER), json={"decision": "approved"})
    assert r.status_code == 400, r.text  # בלי סיבה
    r = client.post(url, headers=as_(SUPER), json={"decision": "approved", "note": "  "})
    assert r.status_code == 400, r.text
    r = client.post(url, headers=as_(SUPER), json={"decision": "approved", "note": "המבחן מחר והמרכזת בחופשה"})
    assert r.status_code == 200, r.text
    db.expire_all()
    req = db.get(ApprovalRequest, req.id)
    assert req.status == RequestStatus.approved
    assert db.get(Event, req.event_id).status == EventStatus.published
    hanhala, miriam = _user(db, SUPER), _user(db, "miriam")
    v = req.decisions[0]
    assert v.decision == "approved" and v.recorded_by_id == hanhala.id
    rec = next(h for h in _history(db, "approval", req.id) if h.action == "אישור של תפקיד-על במקום המרכזת")
    assert rec.actor_id == hanhala.id and rec.reason == "המבחן מחר והמרכזת בחופשה"
    assert rec.new_value["on_behalf_of"] == [miriam.full_name]
    n = _last_note(db, miriam, "super_role_decision")
    assert n is not None and hanhala.full_name in n.title and "המבחן מחר" in (n.body or "")


def test_super_role_may_also_reject(client, as_, db, no_availability):
    req = _approval_request(client, as_, db, urgent=True)
    r = client.post(f"/api/approvals/{req.id}/vote", headers=as_(SUPER),
                    json={"decision": "rejected", "note": "יש מבחן אחר באותו יום"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ApprovalRequest, req.id).status == RequestStatus.rejected


def test_super_role_after_coordinator_did_not_answer_in_time(client, as_, db, no_availability):
    req = _approval_request(client, as_, db, urgent=False)
    with clock.frozen(req.reminder_at + timedelta(minutes=5)):  # עבר חצי מזמן התגובה (כמו המזכירות, החלטה 505)
        r = client.post(f"/api/approvals/{req.id}/vote", headers=as_(SUPER),
                        json={"decision": "approved", "note": "המרכזת לא ענתה"})
        assert r.status_code == 200, r.text


def test_super_role_cannot_decide_her_own_request(client, as_, db, no_availability):
    req = _approval_request(client, as_, db, urgent=True)
    chana = _user(db, "chana")
    chana.roles = [Role.coordinator.value, Role.super_role.value]  # חנה, המבקשת, מקבלת גם תפקיד-על
    db.commit()
    try:
        r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("chana"),
                        json={"decision": "approved", "note": "שלי"})
        assert r.status_code == 403, r.text
    finally:
        chana.roles = [Role.coordinator.value]
        db.commit()


# ---------------- בקשת דחייה ----------------

def _postpone(db, *, days_ahead: int, created_ago: timedelta, by: str | None = None) -> PostponeRequest:
    """בקשת דחייה של תלמידה על מבחן של מרים בעוד days_ahead ימי לימודים."""
    student = _user(db, "talmida").student
    miriam = _user(db, "miriam")
    subj = db.query(Subject).filter(Subject.coordinator_id == miriam.id).order_by(Subject.id).first()
    e = Event(type=EventType.internal_exam, title=f"R1 דחייה #{next(_counter)}", subject_id=subj.id,
              group_type=GroupType.institution, group_id=None, date=SchoolDays(db).add(today(), days_ahead),
              time=time(9), owner_id=miriam.id, typed_by_id=miriam.id, status=EventStatus.published, postponable=True)
    db.add(e)
    db.flush()
    db.add(EventParticipant(event_id=e.id, student_id=student.id))
    r = PostponeRequest(student_id=student.id, event_id=e.id, reason="מחלה", status=PostponeStatus.pending,
                        created_at=clock.now() - created_ago, submitted_by_id=_user(db, by).id if by else None)
    db.add(r)
    db.commit()
    return r


def test_postpone_regular_request_in_time_is_403(client, as_, db):
    r = _postpone(db, days_ahead=40, created_ago=timedelta(minutes=5))
    res = client.post(f"/api/postpone/{r.id}/decide", headers=as_(SUPER), json={"approve": True, "note": "x"})
    assert res.status_code == 403, res.text
    rows = {x["id"]: x for x in client.get("/api/postpone", headers=as_(SUPER)).json()}
    assert rows[r.id]["super_may_decide"] is False


def test_postpone_overdue_needs_reason_and_student_sees_only_the_decision(client, as_, db):
    r = _postpone(db, days_ahead=40, created_ago=timedelta(days=20))
    url = f"/api/postpone/{r.id}/decide"
    rows = {x["id"]: x for x in client.get("/api/postpone", headers=as_(SUPER)).json()}
    assert rows[r.id]["super_may_decide"] is True
    assert client.post(url, headers=as_(SUPER), json={"approve": False}).status_code == 400
    res = client.post(url, headers=as_(SUPER), json={"approve": False, "note": "אין אישור רפואי"})
    assert res.status_code == 200, res.text
    db.expire_all()
    r = db.get(PostponeRequest, r.id)
    assert r.status == PostponeStatus.rejected and r.decided_by_id == _user(db, SUPER).id
    assert r.decision_note is None  # הסיבה לא מגיעה לתלמידה
    st_note = db.query(Notification).filter_by(kind="postpone_decision").order_by(Notification.id.desc()).first()
    assert st_note is not None and "אין אישור רפואי" not in (st_note.body or "")
    rec = next(h for h in _history(db, "postpone", r.id) if h.action == "החלטה של תפקיד-על במקום המרכזת")
    assert rec.reason == "אין אישור רפואי"
    assert _last_note(db, _user(db, "miriam"), "super_role_decision") is not None


def test_postpone_urgent_exam_may_be_decided_right_away(client, as_, db):
    r = _postpone(db, days_ahead=1, created_ago=timedelta(minutes=5))
    res = client.post(f"/api/postpone/{r.id}/decide", headers=as_(SUPER), json={"approve": True, "note": "המבחן מחר"})
    assert res.status_code == 200, res.text


def test_postpone_super_role_cannot_decide_what_she_submitted(client, as_, db):
    r = _postpone(db, days_ahead=1, created_ago=timedelta(days=20), by="rivka")  # מזכירה ותפקיד-על
    res = client.post(f"/api/postpone/{r.id}/decide", headers=as_("rivka"), json={"approve": True, "note": "x"})
    assert res.status_code == 403, res.text


# ---------------- זכאות להשלמה ----------------

def _duty_request(db, *, by: str = "talmida", created_ago: timedelta = timedelta(0)) -> MakeupRequest:
    student = _user(db, "talmida").student
    miriam = _user(db, "miriam")
    subj = db.query(Subject).filter(Subject.coordinator_id == miriam.id).order_by(Subject.id).first()
    e = Event(type=EventType.internal_exam, title=f"R1 זכאות #{next(_counter)}", subject_id=subj.id,
              group_type=GroupType.institution, group_id=None, date=today() - timedelta(days=10), time=time(9),
              owner_id=miriam.id, typed_by_id=miriam.id, status=EventStatus.published)
    db.add(e)
    db.flush()
    db.add(EventParticipant(event_id=e.id, student_id=student.id))
    db.flush()
    d = mk.create_debt(db, student, e, mk.DebtReason.absent, _user(db, "sara"))
    db.commit()
    mr = mr_svc.open_requests(db, [d], _user(db, by))[0]
    mr.created_at = clock.now() - created_ago
    db.commit()
    return mr


def test_eligibility_regular_request_in_time_is_403(client, as_, db):
    mr = _duty_request(db)
    rows = {x["id"]: x for x in client.get("/api/makeup-requests/eligibility", headers=as_(SUPER)).json()}
    assert mr.id in rows and rows[mr.id]["super_may_decide"] is False  # תפקיד-על רואה את כל המוסד
    res = client.post("/api/makeup-requests/eligibility", headers=as_(SUPER),
                      json={"ids": [mr.id], "approve": True, "note": "x"})
    assert res.status_code == 403, res.text


def test_eligibility_overdue_with_reason(client, as_, db):
    mr = _duty_request(db, created_ago=timedelta(days=30))
    url = "/api/makeup-requests/eligibility"
    assert client.post(url, headers=as_(SUPER), json={"ids": [mr.id], "approve": True}).status_code == 400
    res = client.post(url, headers=as_(SUPER), json={"ids": [mr.id], "approve": True, "note": "ממתינה חודש"})
    assert res.status_code == 200, res.text
    db.expire_all()
    mr = db.get(MakeupRequest, mr.id)
    assert mr.status != MRStatus.awaiting_eligibility and mr.eligibility_by_id == _user(db, SUPER).id
    assert mr.eligibility_note is None  # הסיבה – למרכזת ובהיסטוריה
    rec = next(h for h in _history(db, "makeup_request", mr.id) if h.action == "החלטת זכאות של תפקיד-על במקום המרכזת")
    assert rec.reason == "ממתינה חודש" and rec.actor_id == _user(db, SUPER).id
    assert _last_note(db, _user(db, "miriam"), "super_role_decision") is not None


def test_eligibility_super_role_cannot_decide_what_she_opened(client, as_, db):
    mr = _duty_request(db, by="rivka", created_ago=timedelta(days=30))
    res = client.post("/api/makeup-requests/eligibility", headers=as_("rivka"),
                      json={"ids": [mr.id], "approve": True, "note": "x"})
    assert res.status_code == 403, res.text


def test_coordinator_who_is_not_super_still_gets_403_outside_her_subjects(client, as_, db):
    mr = _duty_request(db, created_ago=timedelta(days=30))
    res = client.post("/api/makeup-requests/eligibility", headers=as_("chana"), json={"ids": [mr.id], "approve": True})
    assert res.status_code == 403
