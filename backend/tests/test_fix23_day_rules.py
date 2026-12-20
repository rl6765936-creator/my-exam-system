"""FIX23 (#264): פרסום ביום שהפך לחג, הזזה לאותו תאריך, ואישור עצמי בשינוי תאריך.

טכנולוגי §5.1, §5.4 · עסקי §5.2.5, §8.2 #8, §8.6 · החלטות 182, 506, 980–982.
"""
from contextlib import contextmanager
from datetime import timedelta

from app.clock import today
from app.models import (
    ApprovalRequest, DayType, Event, EventStatus, History, Notification, RequestStatus, User,
)
from app.services import school_calendar as cal
from app.services.school_calendar import SchoolDays
from tests.test_chain import _days, _event, _preview, _send, no_availability  # noqa: F401
from tests.test_events_flow import _body


def _create(client, as_, db, user, subj, spec, d, **kw):
    r = client.post("/api/events", headers=as_(user), json=_body(db, user, subj, spec, d, **kw))
    assert r.status_code == 200, r.text
    return r.json()


@contextmanager
def _holiday(db, d, name="חג בדיקה FIX23"):
    """המזכירות מגדירות את היום כחג, ובסוף מחזירות אותו להיות יום לימודים."""
    sec = db.query(User).filter_by(username="sara").one()
    cal.set_period(db, d, d, DayType.holiday, name, sec)
    db.commit()
    try:
        yield
    finally:
        cal.remove_period(db, d, d, sec)
        db.commit()


# ======================= 1. פרסום ביום שהפך לחג =======================

def test_publish_draft_on_day_that_became_holiday_is_refused(client, as_, db):
    d = SchoolDays(db).next_school_day(today() + timedelta(days=95))
    out = _create(client, as_, db, "miriam", "לקויות למידה", "חינוך מיוחד", d, title="FIX23-טיוטה", draft=True)
    assert out["status"] == "draft", out
    eid = out["event"]["id"]
    with _holiday(db, d):
        r = client.post(f"/api/events/{eid}/publish", headers=as_("miriam"),
                        json={"confirm_load": True, "send_request": True})
        assert r.status_code == 400, r.text
        assert "not_school_day" in r.text
        db.expire_all()
        assert db.get(Event, eid).status == EventStatus.draft


def test_create_request_approved_after_day_became_holiday_is_stale(client, as_, db):
    d = SchoolDays(db).next_school_day(today() + timedelta(days=120))
    m = _create(client, as_, db, "miriam", "דידקטיקה בחינוך המיוחד", "חינוך מיוחד", d, title="FIX23-מרים-3")
    assert m["status"] == "published"
    c = _create(client, as_, db, "chana", "מבני נתונים", "מחשבים", d, title="FIX23-חנה-3", send_request=True)
    assert c["status"] == "pending_approval", c
    eid = c["event"]["id"]
    with _holiday(db, d):
        r = client.post(f"/api/approvals/{c['request_id']}/decide", headers=as_("miriam"),
                        json={"decision": "approved"})
        assert r.status_code == 200, r.text
        db.expire_all()
        e, req = db.get(Event, eid), db.get(ApprovalRequest, c["request_id"])
        assert e.status != EventStatus.published, (e.status, req.status)
        assert req.status == RequestStatus.cancelled and "אינו יום לימודים" in (req.close_reason or "")
        note = db.query(Notification).filter_by(user_id=e.owner_id, kind="approval_stale").order_by(
            Notification.id.desc()).first()
        assert note is not None
        assert "מועדים חלופיים" in (note.body or "") or "אין תאריך פנוי" in (note.body or ""), note.body


def test_date_request_approved_after_target_became_holiday_is_stale(client, as_, db):
    sd = SchoolDays(db)
    d1 = sd.next_school_day(today() + timedelta(days=110))
    d2 = sd.next_school_day(sd.add(d1, 1))
    c = _create(client, as_, db, "chana", "מבני נתונים", "מחשבים", d1, title="FIX23-חנה")
    m = _create(client, as_, db, "miriam", "לקויות למידה", "חינוך מיוחד", d2, title="FIX23-מרים", allow_advance=True)
    assert c["status"] == m["status"] == "published", (c, m)
    eid = m["event"]["id"]
    r = client.post(f"/api/events/{eid}/change-date", headers=as_("miriam"),
                    json={"date": d1.isoformat(), "reason": "בדיקה", "send_request": True})
    assert r.status_code == 200 and r.json()["status"] == "pending", r.text
    rid = r.json()["request_id"]
    with _holiday(db, d1):
        r = client.post(f"/api/approvals/{rid}/decide", headers=as_("chana"), json={"decision": "approved"})
        assert r.status_code == 200, r.text
        db.expire_all()
        e, req = db.get(Event, eid), db.get(ApprovalRequest, rid)
        assert e.date == d2 and e.status == EventStatus.published
        assert req.status == RequestStatus.cancelled and "אינו יום לימודים" in (req.close_reason or "")


def test_chain_cancelled_when_first_exam_target_became_holiday(client, as_, db, no_availability):  # noqa: F811
    """המבחן הראשון בשרשרת אמור לזוז ליום שהפך בינתיים לחג: השרשרת נכשלת ושום דבר לא זז.
    היום של מרים (d4) תפוס רק ביום החסום של חנה, ולכן החג לא מזיז את המבחן של חנה."""
    d = _days(db, 10)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], blocked_after=1, max_postpone_days=3)
    chains = _preview(client, as_, a, d[4])["chains"]
    assert chains, "אמורה להימצא שרשרת"
    rid = _send(client, as_, a, chains[0]["steps"]).json()["request_id"]
    with _holiday(db, d[4]):
        client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
        db.expire_all()
        req = db.get(ApprovalRequest, rid)
        assert db.get(Event, a.id).date == d[1], "המבחן הראשון לא אמור לזוז לחג"
        assert req.status == RequestStatus.cancelled
        assert "אינו יום לימודים" in (req.close_reason or ""), req.close_reason
        assert db.get(Event, b.id).date == d[3]


# ======================= 2. שינוי לאותו תאריך =======================

def test_change_date_to_same_date_is_400_and_changes_nothing(client, as_, db):
    d = SchoolDays(db).next_school_day(today() + timedelta(days=90))
    out = _create(client, as_, db, "miriam", "לקויות למידה", "חינוך מיוחד", d, title="FIX23-אותו-תאריך")
    assert out["status"] == "published", out
    eid = out["event"]["id"]
    r = client.post(f"/api/events/{eid}/change-date", headers=as_("miriam"),
                    json={"date": d.isoformat(), "reason": "בדיקה"})
    assert r.status_code == 400, r.text
    assert "התאריך החדש זהה לתאריך הנוכחי" in r.text
    db.expire_all()
    assert not db.get(Event, eid).moved
    assert db.query(Notification).filter_by(kind="event_moved", ref_id=eid).count() == 0
    assert db.query(History).filter_by(entity_type="event", entity_id=eid).filter(
        History.action.like("שינוי תאריך%")).count() == 0


# ======================= 3. אישור עצמי בשינוי תאריך =======================

def test_change_date_onto_own_exam_records_self_approval(client, as_, db):
    sd = SchoolDays(db)
    d1 = sd.next_school_day(today() + timedelta(days=100))
    d2 = sd.next_school_day(sd.add(d1, 3))
    a = _create(client, as_, db, "miriam", "לקויות למידה", "חינוך מיוחד", d1, title="FIX23-עצמי-א")
    b = _create(client, as_, db, "miriam", "דידקטיקה בחינוך המיוחד", "חינוך מיוחד", d2, title="FIX23-עצמי-ב")
    assert a["status"] == b["status"] == "published", (a, b)
    eid = a["event"]["id"]
    r = client.post(f"/api/events/{eid}/change-date", headers=as_("miriam"),
                    json={"date": d2.isoformat(), "reason": "בדיקה"})
    assert r.status_code == 200 and r.json()["status"] == "published", r.text
    db.expire_all()
    assert db.get(Event, eid).date == d2
    acts = [h.action for h in db.query(History).filter_by(entity_type="event", entity_id=eid).order_by(History.id)]
    assert "אישור עצמי של התנגשות" in acts, acts
    assert acts.index("אישור עצמי של התנגשות") < acts.index("שינוי תאריך")
