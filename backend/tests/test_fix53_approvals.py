"""FIX53 (#316): החלטות במקביל על בקשת אישור, בקשה שהוקלדה בשם מרכזת, והסלמה לדחופה עם מייל (החלטות 1220–1223)."""
import threading
from itertools import count
from datetime import datetime, time, timedelta

import pytest
from fastapi import HTTPException

from app import clock
from app.clock import now, today
from app.db import SessionLocal
from app.models import (
    ApprovalRequest, Event, EventParticipant, EventStatus, History, Notification, RequestStatus, User,
)
from app.services import approvals
from app.services import super_role as super_svc
from app.services.school_calendar import SchoolDays
from app.services.util import fmt_date
from tests.test_approvals import _body, _mails, _publish, _request, no_availability  # noqa: F401


_days = count()


def _day(db):
    """ימים משלנו ולא המונה של test_approvals: קבצי בדיקות אחרים מקבלים את אותם ימים כמו בלי הקובץ הזה."""
    return SchoolDays(db).add(today(), 6000 + 2 * next(_days))


def _user(db, name) -> User:
    return db.query(User).filter_by(username=name).one()


def _in_parallel(rid, first, second):
    """שתי פעולות על אותה בקשה, בשתי טרנזקציות: שתיהן קראו את הבקשה לפני שאחת מהן נשמרה, והשנייה מתחילה
    כשהראשונה עוד לא עשתה commit. מחזירה את השגיאה של השנייה (או None)."""
    s1, s2 = SessionLocal(), SessionLocal()
    errors: list[Exception] = []

    def run_second():
        try:
            second(s2, r2)
            s2.commit()
        except Exception as ex:  # noqa: BLE001 – הבדיקה מסתכלת על השגיאה
            s2.rollback()
            errors.append(ex)

    try:
        r1, r2 = s1.get(ApprovalRequest, rid), s2.get(ApprovalRequest, rid)
        for r in (r1, r2):
            _ = [v.decision for v in r.decisions], r.status, r.event.status, r.requester
        first(s1, r1)
        t = threading.Thread(target=run_second)
        t.start()
        t.join(0.7)  # בלי נעילה השנייה מסיימת כאן; עם נעילה היא מחכה ל-commit של הראשונה
        s1.commit()
        t.join(30)
        assert not t.is_alive()
    finally:
        s1.close()
        s2.close()
    return errors[0] if errors else None


def _vote(name, decision="approved", note=None):
    return lambda s, r: approvals.vote(s, r, _user(s, name), decision, note)


def _count(db, rid, action):
    return db.query(History).filter_by(entity_type="approval", entity_id=rid, action=action).count()


# ---------------- החלטות במקביל ----------------

def test_two_approvers_at_the_same_moment_execute_the_request(client, as_, db, no_availability):  # noqa: F811
    req, eid = _request(client, as_, db, _day(db), others=("miriam", "dvora"))
    assert _in_parallel(req.id, _vote("miriam"), _vote("dvora")) is None
    db.expire_all()
    assert all(v.decision == "approved" for v in req.decisions)
    assert req.status == RequestStatus.approved
    assert db.get(Event, eid).status == EventStatus.published


def test_double_click_executes_once(client, as_, db, no_availability):  # noqa: F811
    req, _ = _request(client, as_, db, _day(db))
    err = _in_parallel(req.id, _vote("miriam"), _vote("miriam"))
    assert isinstance(err, HTTPException) and err.status_code == 409
    db.expire_all()
    assert req.status == RequestStatus.approved
    assert _count(db, req.id, "אישור") == 1
    assert db.query(Notification).filter_by(kind="approval_result", ref_id=req.id,
                                            user_id=req.requester_id).count() == 1


def test_coordinator_and_super_role_at_the_same_moment(client, as_, db, no_availability):  # noqa: F811
    req, _ = _request(client, as_, db, _day(db), urgent=True)
    rid = req.id
    err = _in_parallel(rid, _vote("miriam"),
                       lambda s, r: super_svc.decide(s, "approval", rid, _user(s, "leah"), False, "דחוף"))
    assert isinstance(err, HTTPException) and err.status_code == 409
    db.expire_all()
    assert req.status == RequestStatus.approved
    assert _count(db, rid, super_svc.HISTORY[False]) == 0


def test_cancel_and_approve_at_the_same_moment(client, as_, db, no_availability):  # noqa: F811
    req, eid = _request(client, as_, db, _day(db))
    err = _in_parallel(req.id, lambda s, r: approvals.cancel_by_requester(s, r, _user(s, "chana")), _vote("miriam"))
    assert isinstance(err, HTTPException) and err.status_code == 409
    db.expire_all()
    assert req.status == RequestStatus.cancelled
    assert db.get(Event, eid).status == EventStatus.draft


def test_approve_while_the_job_expires_the_request(client, as_, db, no_availability):  # noqa: F811
    """המשימה מפקיעה, והמרכזת לוחצת "לאשר" באותו רגע: הבקשה נשארת "פקעה" והאירוע לא מתפרסם."""
    req, eid = _request(client, as_, db, _day(db))
    req.due_at = now() - timedelta(minutes=1)
    db.commit()
    err = _in_parallel(req.id, lambda s, r: approvals.tick(s), _vote("miriam"))
    assert isinstance(err, HTTPException) and err.status_code == 409
    db.expire_all()
    assert req.status == RequestStatus.expired and db.get(Event, eid).status == EventStatus.expired


def test_tick_executes_a_stuck_request_that_everyone_approved(client, as_, db, no_availability):  # noqa: F811
    """בקשה שנתקעה לפני התיקון (כל הקולות "אישרה" והיא עוד ממתינה): המשימה מבצעת אותה ולא מפקיעה."""
    req, eid = _request(client, as_, db, _day(db), others=("miriam", "dvora"))
    for v in req.decisions:
        v.decision, v.decided_at, v.recorded_by_id = "approved", now(), v.approver_id
    req.due_at = now() - timedelta(minutes=1)
    db.commit()
    res = approvals.tick(db)
    db.commit()
    assert res["completed"] == 1
    db.expire_all()
    assert req.status == RequestStatus.approved
    assert db.get(Event, eid).status == EventStatus.published


# ---------------- בקשה שהוקלדה בשם מרכזת ----------------

@pytest.fixture()
def sara_super(db):
    """שרה: מזכירה וגם תפקיד-על."""
    sara = _user(db, "sara")
    old = list(sara.roles)
    sara.roles = ["secretary", "super_role"]
    db.commit()
    yield sara
    db.expire_all()
    _user(db, "sara").roles = old
    db.commit()


def _published_for_chana(client, as_, db, d):
    """מבחן שפורסם: שרה הקלידה בשם חנה, ולכן היא רשאית לנהל אותו."""
    r = client.post("/api/events", headers=as_("sara"),
                    json=_body(db, "chana", d, confirm_load=True, on_behalf_of=_user(db, "chana").id))
    assert r.status_code == 200 and r.json()["status"] == "published", r.text
    return r.json()["event"]["id"]


def _super_row(client, as_, who, rid):
    return next(x for x in client.get("/api/super/requests", headers=as_(who)).json()
                if (x["type"], x["id"]) == ("approval", rid))


def _assert_cannot_decide(client, as_, rid):
    assert _super_row(client, as_, "sara", rid)["can_decide"] is False
    r = client.post("/api/super/requests/decide", headers=as_("sara"),
                    json={"type": "approval", "id": rid, "approve": True, "reason": "דחוף"})
    assert r.status_code == 403, r.text
    assert _super_row(client, as_, "leah", rid)["can_decide"] is True  # בעלת תפקיד-על אחרת רשאית


def test_super_role_cannot_decide_a_date_request_she_typed(client, as_, db, no_availability, sara_super):  # noqa: F811
    d2, d = _day(db), _day(db)
    _publish(client, as_, db, "miriam", d)
    eid = _published_for_chana(client, as_, db, d2)
    r = client.post(f"/api/events/{eid}/change-date", headers=as_("sara"),
                    json={"date": d.isoformat(), "reason": "בקשה", "send_request": True, "urgent": True})
    assert r.status_code == 200 and r.json()["status"] == "pending", r.text
    rid = r.json()["request_id"]
    _assert_cannot_decide(client, as_, rid)
    # התאריך שמוצג הוא זה שעליו מחליטים, לא התאריך הישן
    sub = _super_row(client, as_, "leah", rid)["subtitle"]
    assert fmt_date(d) in sub and fmt_date(d2) not in sub
    # ההיסטוריה: בשם חנה, והקלידה שרה. והבקשה ב"בקשות ששלחתי" של שרה
    h = db.query(History).filter_by(entity_type="approval", entity_id=rid, action="נשלחה").one()
    assert (h.actor_id, h.typed_by_id) == (_user(db, "chana").id, _user(db, "sara").id)
    assert rid in [x["id"] for x in client.get("/api/approvals/mine", headers=as_("sara")).json()]


def test_super_role_cannot_decide_a_list_request_she_typed(client, as_, db, no_availability, sara_super):  # noqa: F811
    d = _day(db)
    eid = _published_for_chana(client, as_, db, d)
    e = db.get(Event, eid)
    p = e.participants[0]
    p.manually_excluded = True  # תלמידה שהוצאה, ועכשיו מחזירים אותה ביום שיש לה מבחן של מרים
    other = db.get(Event, _publish(client, as_, db, "miriam", _day(db)))
    other.date = d
    if p.student_id not in {x.student_id for x in other.participants}:
        db.add(EventParticipant(event_id=other.id, student_id=p.student_id))
    sid = p.student_id
    db.commit()
    r = client.post(f"/api/events/{eid}/participants", headers=as_("sara"),
                    json={"add": [sid], "remove": [], "reason": "תוספת", "urgent": True})
    assert r.status_code == 200 and r.json()["request_id"], r.text
    _assert_cannot_decide(client, as_, r.json()["request_id"])


def test_super_role_cannot_decide_an_event_she_sent_again(client, as_, db, no_availability, sara_super):  # noqa: F811
    """אירוע שמזכירה אחרת הקלידה ונדחה, ושרה שלחה שוב לאישור: שרה היא המגישה, אף שלא הקלידה את האירוע."""
    req, eid = _request(client, as_, db, _day(db))
    approvals.vote(db, req, _user(db, "miriam"), "rejected", "לא מתאים")
    db.get(Event, eid).typed_by_id = _user(db, "leah").id
    db.commit()
    r = client.post(f"/api/events/{eid}/publish", headers=as_("sara"),
                    json={"send_request": True, "urgent": True, "confirm_load": True})
    assert r.status_code == 200 and r.json()["status"] == "pending_approval", r.text
    assert _super_row(client, as_, "sara", r.json()["request_id"])["can_decide"] is False


# ---------------- הסלמה לדחופה ----------------

def _escalate(client, as_, db, *, reminded):
    """בקשה רגילה, ואז tick יומיים לפני המבחן. reminded=None: גם מועד התזכורת כבר עבר והיא עוד לא נשלחה."""
    d = _day(db)
    req, _ = _request(client, as_, db, d, others=("miriam", "dvora"))
    late = datetime.combine(SchoolDays(db).add(d, -2), time(8, 0))
    req.due_at = late + timedelta(days=5)
    req.reminder_at = late - timedelta(hours=1) if reminded is None else late + timedelta(days=2)
    db.commit()
    approvals.vote(db, req, _user(db, "dvora"), "approved", None)
    db.commit()
    title = _body(db, "chana", d)["title"]
    assert not _mails(db, "miriam", title)
    with clock.frozen(late):
        approvals.tick(db)
        db.commit()
        approvals.tick(db)  # ריצה חוזרת לא שולחת שוב
        db.commit()
    db.expire_all()
    return req, title


def test_escalation_to_urgent_mails_open_approvers_at_once(client, as_, db, no_availability):  # noqa: F811
    req, title = _escalate(client, as_, db, reminded=False)
    assert req.urgent and not req.reminded
    mails = _mails(db, "miriam", title)
    assert len(mails) == 1 and "דחופה" in mails[0].subject and f"/approvals/{req.id}" in mails[0].html
    assert not _mails(db, "dvora", title)  # כבר ענתה


def test_escalation_when_the_reminder_is_due_sends_one_mail(client, as_, db, no_availability):  # noqa: F811
    req, title = _escalate(client, as_, db, reminded=None)
    assert req.urgent and req.reminded
    assert len(_mails(db, "miriam", title)) == 1
