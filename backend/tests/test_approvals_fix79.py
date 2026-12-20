"""FIX79 (#369, החלטה 1510): מבחן מתנגש שבוטל יורד מבקשות אישור פתוחות.

מרים מפרסמת X, חנה שולחת בקשה על Y באותו יום, ומרים מבטלת את X. מרים כבר לא נפגעת: הקול שלה יורד.
לא נשאר קול פתוח – הבדיקה החוזרת והביצוע הרגילים, ו-Y מתפרסם (אין התנגשות, ולכן זה לא אישור אוטומטי).
נשארו מרכזות אחרות – הבקשה ממשיכה לחכות רק להן.
"""
from __future__ import annotations

import pytest

from app.models import ApprovalRequest, Availability, Event, EventStatus, History, Notification, RequestStatus

from .test_approvals import _body, _day, _publish, _user


@pytest.fixture()
def no_availability(db):
    """אף מרכזת לא "לא זמינה" בתחילת הבדיקה ובסופה."""
    db.query(Availability).delete()
    db.commit()
    yield
    db.query(Availability).delete()
    db.commit()


def _request_against(client, as_, db, d, others):
    ids = {o: _publish(client, as_, db, o, d) for o in others}
    r = client.post("/api/events", headers=as_("chana"), json=_body(db, "chana", d, send_request=True, confirm_load=True))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "pending_approval", out
    return ids, out["request_id"], out["event"]["id"]


def _cancel(client, as_, who, eid):
    r = client.post(f"/api/events/{eid}/cancel", headers=as_(who), json={"reason": "המורה חולה"})
    assert r.status_code == 200, r.text


def _home_approvals(client, as_, who):
    home = client.get("/api/home/coordinator", headers=as_(who)).json()
    return [a["id"] for a in home["actions"] if a["type"] == "approval"]


def test_only_clash_cancelled_publishes_the_waiting_exam(client, as_, db, no_availability):
    d = _day(db)
    ids, rq, y = _request_against(client, as_, db, d, ["miriam"])
    _cancel(client, as_, "miriam", ids["miriam"])
    db.expire_all()
    req = db.get(ApprovalRequest, rq)
    assert req.status == RequestStatus.approved
    assert db.get(Event, y).status == EventStatus.published
    assert req.decisions == []
    assert all(c.get("event_id") != ids["miriam"] for c in req.clashes or [])
    # מרים כבר לא מתבקשת לאשר
    assert rq not in _home_approvals(client, as_, "miriam")
    assert rq not in [p["id"] for p in client.get("/api/approvals/pending", headers=as_("miriam")).json()]
    # בהיסטוריה: ההתנגשות ירדה, והפרסום
    acts = [h.action for h in db.query(History).filter_by(entity_type="approval", entity_id=rq).all()]
    assert any("המבחן המתנגש בוטל" in a for a in acts), acts
    ev_acts = [h.action for h in db.query(History).filter_by(entity_type="event", entity_id=y).all()]
    assert "פרסום" in ev_acts, ev_acts
    # חנה מקבלת הודעה שהמבחן פורסם כי אין עוד התנגשות – לא "אושרה"
    n = db.query(Notification).filter_by(user_id=_user(db, "chana").id, ref_type="approval", ref_id=rq,
                                         kind="approval_result").one()
    assert "אין עוד התנגשות" in n.title, n.title


def test_other_coordinators_still_needed_keep_the_request_waiting(client, as_, db, no_availability):
    d = _day(db)
    ids, rq, y = _request_against(client, as_, db, d, ["miriam", "esther"])
    _cancel(client, as_, "miriam", ids["miriam"])
    db.expire_all()
    req = db.get(ApprovalRequest, rq)
    assert req.status == RequestStatus.pending
    assert {v.approver_id for v in req.decisions} == {_user(db, "esther").id}
    assert db.get(Event, y).status == EventStatus.pending_approval
    assert rq not in _home_approvals(client, as_, "miriam")
    assert rq in _home_approvals(client, as_, "esther")
    r = client.post(f"/api/approvals/{rq}/vote", headers=as_("esther"), json={"decision": "approved"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Event, y).status == EventStatus.published


def test_last_open_vote_cancelled_after_others_approved_executes(client, as_, db, no_availability):
    d = _day(db)
    ids, rq, y = _request_against(client, as_, db, d, ["miriam", "esther"])
    r = client.post(f"/api/approvals/{rq}/vote", headers=as_("miriam"), json={"decision": "approved"})
    assert r.status_code == 200, r.text
    _cancel(client, as_, "esther", ids["esther"])
    db.expire_all()
    req = db.get(ApprovalRequest, rq)
    assert req.status == RequestStatus.approved
    assert db.get(Event, y).status == EventStatus.published
    # הקול שכבר ניתן נשאר
    assert [v.approver_id for v in req.decisions] == [_user(db, "miriam").id]
