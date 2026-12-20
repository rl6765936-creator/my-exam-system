from datetime import timedelta

from app.clock import today
from app.models import ApprovalRequest, Event, EventStatus, Notification, Specialization, Subject, User
from app.services.school_calendar import SchoolDays


def _body(db, coord_username, subject_name, spec_name, d, **kw):
    subj = db.query(Subject).filter_by(name=subject_name).one()
    spec = db.query(Specialization).filter_by(name=spec_name).one()
    b = {"type": "internal_exam", "title": f"בדיקה – {subject_name}", "subject_id": subj.id,
         "group_type": "specialization", "group_id": spec.id, "date": d.isoformat(), "time": "09:00",
         "blocked_before": 0, "fixed": False, "postponable": True}
    b.update(kw)
    return b


def test_create_clean_event_publishes_and_notifies(client, as_, db):
    d = SchoolDays(db).next_school_day(today() + timedelta(days=40))
    r = client.post("/api/events", headers=as_("miriam"), json=_body(db, "miriam", "לקויות למידה", "חינוך מיוחד", d))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["saved"] and out["status"] == "published"
    eid = out["event"]["id"]
    db.expire_all()
    assert db.query(Notification).filter(Notification.link.like(f"%event={eid}%")).count() > 0


def test_clash_needs_approval_then_approved(client, as_, db):
    # חנה מנסה לקבוע מבחן למחשבים ביום שבו יש למרים מבחן? נבנה התנגשות עם אירוע של חנה עצמה ושל מרים
    sd = SchoolDays(db)
    d = sd.next_school_day(today() + timedelta(days=50))
    r = client.post("/api/events", headers=as_("miriam"), json=_body(db, "miriam", "דידקטיקה בחינוך המיוחד", "חינוך מיוחד", d))
    assert r.json()["status"] == "published"
    # מבחן לכל המחשבים באותו יום – יש תלמידות משותפות לחינוך מיוחד ומחשבים?
    body = _body(db, "chana", "מבני נתונים", "מחשבים", d)
    r = client.post("/api/events", headers=as_("chana"), json=body)
    out = r.json()
    assert out["has_clash"] and out["alternatives"]
    r = client.post("/api/events", headers=as_("chana"), json={**body, "send_request": True})
    out = r.json()
    assert out["status"] == "pending_approval"
    req = db.get(ApprovalRequest, out["request_id"])
    r = client.post(f"/api/approvals/{req.id}/decide", headers=as_("miriam"), json={"decision": "approved"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Event, out["event"]["id"]).status.value == "published"


def test_pending_request_can_be_rejected_with_reason(client, as_, db):
    # הבקשה נבנית כאן ולא נלקחת מנתוני הדמו: בהרצה מלאה בדיקות קודמות כבר מכריעות בה (FIX12)
    d = SchoolDays(db).next_school_day(today() + timedelta(days=70))
    r = client.post("/api/events", headers=as_("miriam"), json=_body(db, "miriam", "דידקטיקה בחינוך המיוחד", "חינוך מיוחד", d))
    assert r.json()["status"] == "published"
    body = _body(db, "chana", "מבני נתונים", "מחשבים", d)
    out = client.post("/api/events", headers=as_("chana"), json={**body, "send_request": True}).json()
    assert out["status"] == "pending_approval"
    req = db.get(ApprovalRequest, out["request_id"])
    assert req.status.value == "pending"
    r = client.post(f"/api/approvals/{req.id}/decide", headers=as_("miriam"), json={"decision": "rejected", "note": "יום עמוס"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ApprovalRequest, req.id).status.value == "rejected"


def test_other_coordinator_sees_planning_only(client, as_, db):
    e = (db.query(Event).join(User, Event.owner_id == User.id)
         .filter(User.username == "miriam", Event.status != EventStatus.draft).first())  # טיוטה רק לבעלת האירוע
    r = client.get(f"/api/events/{e.id}", headers=as_("chana"))
    assert r.status_code == 200
    assert r.json()["full"] is False
    assert "participants" not in r.json() or not r.json()["participants"]
    r = client.get(f"/api/events/{e.id}", headers=as_("miriam"))
    assert r.json()["full"] is True


def test_draft_and_coordinator_home(client, as_):
    r = client.get("/api/home/coordinator", headers=as_("miriam"))
    assert r.status_code == 200
    h = r.json()
    assert {"actions", "info", "sent", "board", "counters"} <= set(h)
    kinds = {a["type"] for a in h["actions"]}
    assert "draft" in kinds or "list" in kinds or "eligibility" in kinds
