"""בקשות אישור על התנגשות (Issue #154, E4): בקשה, מקרים מיוחדים, זמני תגובה, מחליפה ועריכה לפני פרסום.

עסקי §8.2, §5.1.1, §5.1.5 · טכנולוגי §4.4, §5.5, §6 · UML §10.2, BR-04–BR-06, ממצאים F4, F5, F6.

הבדיקות יוצרות אירועים בתאריכים רחוקים ונפרדים (`_day()`), כדי שלא יתנגשו בנתוני הדמו או זו בזו.
חנה (מחשבים) מתנגשת עם מרים (חינוך מיוחד), אסתר (הוראת אנגלית) ודבורה (גננות): יש תלמידות משותפות.
"""
from datetime import date, datetime, time, timedelta
from itertools import count

import pytest

from app import clock
from app.clock import today
from app.models import (
    ApprovalDecision, ApprovalRequest, Availability, EmailOutbox, Event, EventStatus, History,
    Notification, RequestStatus, Specialization, Subject, User,
)
from app.services import approvals
from app.services.school_calendar import SchoolDays

_counter = count()


def _day(db) -> date:
    """יום לימודים פנוי משלו לכל קריאה, רחוק מנתוני הדמו (ובלי ימים חסומים, כי blocked_before=0)."""
    sd = SchoolDays(db)
    return sd.add(today(), 150 + 2 * next(_counter))


SPEC_OF = {"miriam": ("דידקטיקה בחינוך המיוחד", "חינוך מיוחד"), "chana": ("מבני נתונים", "מחשבים"),
           "esther": ("דקדוק אנגלי", "הוראת אנגלית"), "dvora": ("התפתחות הילד", "גננות"),
           "chana_gfx": ("עיצוב גרפי", "גרפיקה")}


def _body(db, who, d, **kw):
    subject_name, spec_name = SPEC_OF[who]
    subj = db.query(Subject).filter_by(name=subject_name).one()
    spec = db.query(Specialization).filter_by(name=spec_name).one()
    b = {"type": "internal_exam", "title": f"E4 – {subject_name} {d.isoformat()}", "subject_id": subj.id,
         "group_type": "specialization", "group_id": spec.id, "date": d.isoformat(), "time": "09:00",
         "blocked_before": 0, "fixed": False, "postponable": True}
    b.update(kw)
    return b


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _publish(client, as_, db, who, d):
    login = "chana" if who == "chana_gfx" else who
    r = client.post("/api/events", headers=as_(login), json=_body(db, who, d, confirm_load=True))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published", r.json()
    return r.json()["event"]["id"]


def _request(client, as_, db, d, *, others=("miriam",), urgent=False, who="chana"):
    """אירועים מפורסמים של `others` ביום d, ואז חנה שולחת בקשת אישור על מבחן מחשבים באותו יום."""
    for o in others:
        _publish(client, as_, db, o, d)
    r = client.post("/api/events", headers=as_(who),
                    json=_body(db, who, d, send_request=True, urgent=urgent, confirm_load=True))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "pending_approval", out
    db.expire_all()
    return db.get(ApprovalRequest, out["request_id"]), out["event"]["id"]


@pytest.fixture()
def no_availability(db):
    """אף מרכזת לא "לא זמינה" בתחילת הבדיקה ובסופה."""
    db.query(Availability).delete()
    db.commit()
    yield
    db.query(Availability).delete()
    db.commit()


# ======================= [069] בקשת אישור =======================

def test_request_goes_to_every_affected_coordinator_on_screen_and_by_email(client, as_, db, no_availability):
    d = _day(db)
    req, eid = _request(client, as_, db, d, others=("miriam", "esther", "dvora"))
    approvers = {v.approver_id for v in req.decisions}
    assert approvers == {_user(db, u).id for u in ("miriam", "esther", "dvora")}
    assert _user(db, "chana").id not in approvers
    for u in ("miriam", "esther", "dvora"):
        # במסך: "בקשות ממתינות"
        pending = client.get("/api/approvals/pending", headers=as_(u)).json()
        assert req.id in [p["id"] for p in pending]
        home = client.get("/api/home/coordinator", headers=as_(u)).json()
        assert any(a["type"] == "approval" and a["id"] == req.id for a in home["actions"])
        # בפעמון ובמייל, עם קישור לדף הבקשה
        n = db.query(Notification).filter_by(user_id=_user(db, u).id, kind="approval_request", ref_id=req.id).all()
        assert n and n[0].link == f"/approvals/{req.id}"
        mails = db.query(EmailOutbox).filter(EmailOutbox.to == f"{u}@example.org",
                                             EmailOutbox.subject.like(f"%{_body(db, 'chana', d)['title']}%")).all()
        assert mails, u
        assert f"/approvals/{req.id}" in mails[0].html


def test_email_preference_digest_skips_immediate_mail_but_urgent_always_mails(client, as_, db, no_availability):
    miriam = _user(db, "miriam")
    miriam.settings = {**(miriam.settings or {}), "approval_email": "digest"}
    db.commit()
    try:
        d = _day(db)
        req, _ = _request(client, as_, db, d)
        title = _body(db, "chana", d)["title"]
        assert not db.query(EmailOutbox).filter(EmailOutbox.to == "miriam@example.org",
                                                EmailOutbox.subject.like(f"%{title}%")).count()
        d2 = _day(db)
        _request(client, as_, db, d2, urgent=True)
        title2 = _body(db, "chana", d2)["title"]
        assert db.query(EmailOutbox).filter(EmailOutbox.to == "miriam@example.org",
                                            EmailOutbox.subject.like(f"%{title2}%")).count()
    finally:
        miriam.settings = {k: v for k, v in (miriam.settings or {}).items() if k != "approval_email"}
        db.commit()


def test_published_only_after_all_approved(client, as_, db, no_availability):
    d = _day(db)
    req, eid = _request(client, as_, db, d, others=("miriam", "esther"))
    r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("miriam"), json={"decision": "approved"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Event, eid).status == EventStatus.pending_approval
    assert db.get(ApprovalRequest, req.id).status == RequestStatus.pending
    r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("esther"), json={"decision": "approved"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Event, eid).status == EventStatus.published
    assert db.get(ApprovalRequest, req.id).status == RequestStatus.approved
    assert db.query(Notification).filter_by(user_id=_user(db, "chana").id, kind="approval_result",
                                            ref_type="approval", ref_id=req.id).count() == 1


def test_reject_needs_reason_and_notifies_requester(client, as_, db, no_availability):
    d = _day(db)
    req, eid = _request(client, as_, db, d, others=("miriam", "esther"))
    r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("miriam"), json={"decision": "rejected"})
    assert r.status_code == 400
    r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("miriam"),
                    json={"decision": "rejected", "note": "יש להן פרויקט"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ApprovalRequest, req.id).status == RequestStatus.rejected
    assert db.get(Event, eid).status == EventStatus.rejected
    n = db.query(Notification).filter_by(user_id=_user(db, "chana").id, kind="approval_result",
                                         ref_type="approval", ref_id=req.id).one()
    assert "יש להן פרויקט" in n.body and "נדחתה" in n.title
    # בקשה שנסגרה – אי אפשר להצביע שוב
    r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("esther"), json={"decision": "approved"})
    assert r.status_code == 409


def test_pending_event_is_hidden_from_students(client, as_, db, no_availability):
    d = _day(db)
    req, eid = _request(client, as_, db, d)
    talmida = db.query(User).filter_by(username="talmida").one()
    e = db.get(Event, eid)
    assert talmida.student_id in {p.student_id for p in e.participants}
    r = client.get("/api/me/events", headers=as_("talmida"))
    assert r.status_code == 200
    assert str(eid) not in {str(x["id"]) for x in r.json()["items"]}
    assert client.get(f"/api/me/events/{eid}", headers=as_("talmida")).status_code == 404
    assert not db.query(Notification).filter(Notification.ref_type == "event", Notification.ref_id == eid,
                                             (Notification.user_id == talmida.id)
                                             | (Notification.student_id == talmida.student_id)).count()


def test_recheck_before_publishing_cancels_when_a_new_clash_appeared(client, as_, db, no_availability):
    """F5: בזמן ההמתנה נוצרה התנגשות חדשה שאף אחת לא אישרה – הבקשה מתבטלת, ולא מתפרסם."""
    d = _day(db)
    req, eid = _request(client, as_, db, d)
    # בינתיים דבורה קבעה מבחן לגננות באותו יום (ההתנגשות עם הבקשה של חנה – בלי אישור של דבורה)
    r = client.post("/api/events", headers=as_("dvora"), json=_body(db, "dvora", d, send_request=True,
                                                                    confirm_load=True))
    assert r.json()["saved"], r.json()
    if r.json()["status"] == "pending_approval":  # דבורה צריכה אישור של חנה – חנה מאשרת
        client.post(f"/api/approvals/{r.json()['request_id']}/vote", headers=as_("chana"),
                    json={"decision": "approved"})
    r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("miriam"), json={"decision": "approved"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    db.expire_all()
    req = db.get(ApprovalRequest, req.id)
    assert req.status == RequestStatus.cancelled and req.close_reason
    assert db.get(Event, eid).status != EventStatus.published
    n = db.query(Notification).filter_by(user_id=_user(db, "chana").id, kind="approval_stale", ref_id=req.id).one()
    assert "דבורה" in n.body


def test_open_request_locks_published_event(client, as_, db, no_availability):
    """בקשה פתוחה נועלת את האירוע לשינויים נוספים (טכנולוגי §5.5 סעיף 6)."""
    d = _day(db)
    eid = _publish(client, as_, db, "chana", d)
    target = _day(db)
    _publish(client, as_, db, "miriam", target)
    r = client.post(f"/api/events/{eid}/change-date", headers=as_("chana"),
                    json={"date": target.isoformat(), "reason": "החלפה", "send_request": True})
    assert r.json()["status"] == "pending", r.json()
    other = _day(db)
    r = client.post(f"/api/events/{eid}/change-date", headers=as_("chana"),
                    json={"date": other.isoformat(), "reason": "שוב"})
    assert r.status_code == 409 and r.json()["code"] == "event_locked"
    r = client.post(f"/api/events/{eid}/cancel", headers=as_("chana"), json={"reason": "ביטול"})
    assert r.status_code == 409


# ======================= [070] מקרים מיוחדים =======================

def test_clash_with_own_event_is_approved_on_the_spot(client, as_, db, no_availability):
    d = _day(db)
    _publish(client, as_, db, "chana_gfx", d)  # גרפיקה – גם של חנה, עם תלמידות משותפות למחשבים
    r = client.post("/api/events", headers=as_("chana"), json=_body(db, "chana", d, send_request=True,
                                                                    confirm_load=True))
    out = r.json()
    assert out["saved"] and out["status"] == "published", out
    assert "request_id" not in out
    db.expire_all()
    assert not db.query(ApprovalRequest).filter_by(event_id=out["event"]["id"]).count()
    h = db.query(History).filter_by(entity_type="event", entity_id=out["event"]["id"],
                                    action="אישור עצמי של התנגשות").one()
    assert h.approver_id == _user(db, "chana").id


def test_requester_sees_phone_of_every_approver(client, as_, db, no_availability):
    d = _day(db)
    req, _ = _request(client, as_, db, d, others=("miriam", "esther"))
    r = client.get(f"/api/approvals/{req.id}", headers=as_("chana"))
    assert r.status_code == 200, r.text
    out = r.json()
    phones = {a["name"]: a["phone"] for a in out["approvers"]}
    assert phones == {"מרים דהן": "052-7100001", "אסתר זך": "052-7100003"}
    assert out["can_cancel"] and not out["can_vote"]
    # והיא מופיעה ב"בקשות ששלחתי"
    assert req.id in [x["id"] for x in client.get("/api/approvals/mine", headers=as_("chana")).json()]
    assert client.get(f"/api/approvals/{req.id}", headers=as_("miriam")).json()["can_vote"]


def test_requester_can_cancel_her_request(client, as_, db, no_availability):
    d = _day(db)
    req, eid = _request(client, as_, db, d)
    assert client.post(f"/api/approvals/{req.id}/cancel", headers=as_("miriam")).status_code == 403
    r = client.post(f"/api/approvals/{req.id}/cancel", headers=as_("chana"))
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ApprovalRequest, req.id).status == RequestStatus.cancelled
    assert db.get(Event, eid).status == EventStatus.draft
    # המאשרת יודעת שהבקשה בוטלה, והיא יורדת מהמסך שלה
    assert db.query(Notification).filter_by(user_id=_user(db, "miriam").id, kind="approval_cancelled",
                                            ref_id=req.id).count() == 1
    assert req.id not in [p["id"] for p in client.get("/api/approvals/pending", headers=as_("miriam")).json()]
    assert client.post(f"/api/approvals/{req.id}/cancel", headers=as_("chana")).status_code == 409


# ======================= [071] זמני תגובה, דחיפות ופקיעה =======================

def _sd_free_week(db) -> date:
    """יום ראשון שבו כל השבוע (א'–ו') ימי לימודים, כדי שחישוב השעות יהיה צפוי."""
    sd = SchoolDays(db)
    d = today() + timedelta(days=60)
    while True:
        d += timedelta(days=1)
        if d.weekday() == 6 and all(sd.is_school_day(d + timedelta(days=i)) for i in range(6)):
            return d


def test_deadline_counts_only_school_hours(db):
    """F4: בקשה ביום שישי לא פוקעת במוצאי שבת – שעות של שבת וחג לא נספרות."""
    sun = _sd_free_week(db)
    fri = sun + timedelta(days=5)
    start = datetime.combine(fri, time(10, 0))
    # שישי 10:00 + 48 שעות: 14 בשישי, שבת לא נספרת, 24 בראשון הבא, 10 בשני
    assert approvals.deadline_after(db, start, 48) == datetime.combine(fri + timedelta(days=3), time(10, 0))
    assert approvals.deadline_after(db, datetime.combine(sun, time(8, 0)), 12) == datetime.combine(sun, time(20, 0))
    # התחלה בשבת – הספירה מתחילה בחצות של יום הלימודים הבא
    sat = fri + timedelta(days=1)
    assert approvals.deadline_after(db, datetime.combine(sat, time(15, 0)), 12) == \
        datetime.combine(sat + timedelta(days=1), time(12, 0))


def test_due_by_urgency_and_auto_urgent_under_three_days(db, client, as_, no_availability):
    sun = _sd_free_week(db)
    with clock.frozen(datetime.combine(sun, time(9, 0))):
        urgent, due = approvals.response_due(db, sun + timedelta(days=30), False)
        assert not urgent and due == datetime.combine(sun + timedelta(days=2), time(9, 0))  # 48 שעות
        urgent, due = approvals.response_due(db, sun + timedelta(days=30), True)
        assert urgent and due == datetime.combine(sun, time(21, 0))  # 12 שעות
        # המבחן בעוד יומיים (פחות מ-3 ימי לימודים) – דחופה אוטומטית
        urgent, _ = approvals.response_due(db, sun + timedelta(days=2), False)
        assert urgent
        urgent, _ = approvals.response_due(db, sun + timedelta(days=3), False)
        assert not urgent


def _make_request_at(client, as_, db, at: datetime, d: date):
    with clock.frozen(at):
        return _request(client, as_, db, d)


def test_reminder_at_half_time_then_expiry_with_alternatives_no_auto_approve(client, as_, db, no_availability):
    sun = _sd_free_week(db)
    d = _day(db)
    req, eid = _make_request_at(client, as_, db, datetime.combine(sun, time(8, 0)), d)
    assert req.due_at == datetime.combine(sun + timedelta(days=2), time(8, 0))
    miriam = _user(db, "miriam")

    def reminders():
        return db.query(Notification).filter_by(user_id=miriam.id, kind="approval_reminder", ref_id=req.id).count()

    with clock.frozen(datetime.combine(sun, time(20, 0))):  # לפני חצי הזמן
        approvals.tick(db)
        db.commit()
    assert reminders() == 0
    with clock.frozen(datetime.combine(sun + timedelta(days=1), time(8, 5))):  # אחרי חצי הזמן
        approvals.tick(db)
        db.commit()
        approvals.tick(db)  # אידמפוטנטית: תזכורת אחת
        db.commit()
    assert reminders() == 1
    db.expire_all()
    assert db.query(Notification).filter_by(user_id=miriam.id, kind="approval_reminder", ref_id=req.id).one().channel \
        is not None
    with clock.frozen(datetime.combine(sun + timedelta(days=2), time(8, 1))):  # עבר הזמן
        res = approvals.tick(db)
        db.commit()
    assert res["expired"] >= 1
    db.expire_all()
    r = db.get(ApprovalRequest, req.id)
    assert r.status == RequestStatus.expired
    assert db.get(Event, eid).status == EventStatus.expired  # אין אישור אוטומטי בשום מקרה
    n = db.query(Notification).filter_by(user_id=_user(db, "chana").id, kind="approval_expired", ref_id=req.id).one()
    assert "מועדים חלופיים" in n.body
    # ההצבעה אחרי הפקיעה נכשלת
    assert client.post(f"/api/approvals/{req.id}/vote", headers=as_("miriam"),
                       json={"decision": "approved"}).status_code == 409


def test_tick_job_is_registered_every_five_minutes():
    from app.services import jobs
    from app import tasks  # noqa: F401
    spec = jobs.get("approvals.tick")
    assert spec.every_minutes == 5


def test_request_becomes_urgent_when_exam_gets_close(client, as_, db, no_availability):
    """UML §10.2: "ממתינה" עוברת ל"ממתינה – דחופה" כשנותרו פחות מ-3 ימים, והיעד מתקצר ל-12 שעות."""
    sd = SchoolDays(db)
    d = _day(db)
    start = datetime.combine(sd.add(d, -10), time(8, 0))
    req, _ = _make_request_at(client, as_, db, start, d)
    assert not req.urgent
    late = datetime.combine(sd.add(d, -2), time(8, 0))
    req.due_at = late + timedelta(days=5)  # כאילו היעד רחוק
    db.commit()
    with clock.frozen(late):
        res = approvals.tick(db)
        db.commit()
    assert res["escalated"] >= 1
    db.expire_all()
    r = db.get(ApprovalRequest, req.id)
    assert r.urgent and r.due_at <= approvals.deadline_after(db, late, 12)


# ======================= [072] לא זמינה ומחליפה =======================

def test_cannot_mark_unavailable_without_substitute(client, as_, db, no_availability):
    until = (today() + timedelta(days=10)).isoformat()
    r = client.put("/api/me/availability", headers=as_("miriam"), json={"until": until})
    assert r.status_code == 400 and "מחליפה" in r.json()["message_he"]
    assert not db.query(Availability).count()


def test_substitute_must_be_available_and_no_cycle(client, as_, db, no_availability):
    until = (today() + timedelta(days=10)).isoformat()
    esther = _user(db, "esther")
    miriam = _user(db, "miriam")
    assert client.put("/api/me/availability", headers=as_("esther"),
                      json={"until": until, "substitute_id": _user(db, "dvora").id}).status_code == 200
    # F6: אסתר לא זמינה – אי אפשר לבחור בה
    r = client.put("/api/me/availability", headers=as_("miriam"), json={"until": until, "substitute_id": esther.id})
    assert r.status_code == 400
    # מעגל: דבורה מחליפה את אסתר, ודבורה בוחרת באסתר (שלא זמינה) – אסור
    r = client.put("/api/me/availability", headers=as_("dvora"), json={"until": until, "substitute_id": esther.id})
    assert r.status_code == 400
    # תאריך שעבר
    r = client.put("/api/me/availability", headers=as_("miriam"),
                   json={"until": (today() - timedelta(days=1)).isoformat(), "substitute_id": _user(db, "dvora").id})
    assert r.status_code == 400
    assert approvals.acting_for(db, miriam.id) is None


def test_requests_routed_to_substitute_and_history_records_her(client, as_, db, no_availability):
    until = (today() + timedelta(days=10)).isoformat()
    dvora = _user(db, "dvora")
    miriam = _user(db, "miriam")
    d = _day(db)
    _publish(client, as_, db, "miriam", d)
    assert client.put("/api/me/availability", headers=as_("miriam"),
                      json={"until": until, "substitute_id": dvora.id}).status_code == 200
    r = client.post("/api/events", headers=as_("chana"), json=_body(db, "chana", d, send_request=True,
                                                                    confirm_load=True))
    rid = r.json()["request_id"]
    db.expire_all()
    vote = db.query(ApprovalDecision).filter_by(request_id=rid).one()
    assert vote.approver_id == miriam.id and vote.acting_id == dvora.id  # original_approver = מרים
    assert db.query(Notification).filter_by(user_id=dvora.id, kind="approval_request", ref_id=rid).count() == 1
    assert rid in [p["id"] for p in client.get("/api/approvals/pending", headers=as_("dvora")).json()]
    assert rid not in [p["id"] for p in client.get("/api/approvals/pending", headers=as_("miriam")).json()]
    r = client.post(f"/api/approvals/{rid}/vote", headers=as_("dvora"), json={"decision": "approved"})
    assert r.status_code == 200, r.text
    db.expire_all()
    h = db.query(History).filter_by(entity_type="approval", entity_id=rid, action="אישור").one()
    assert h.actor_id == dvora.id and h.approver_id == dvora.id
    assert h.new_value["on_behalf_of"] == miriam.full_name
    detail = client.get(f"/api/approvals/{rid}", headers=as_("chana")).json()
    assert detail["approvers"][0]["substitute"] == dvora.full_name


def test_pending_votes_move_to_substitute_and_return_automatically(client, as_, db, no_availability):
    dvora = _user(db, "dvora")
    miriam = _user(db, "miriam")
    d = _day(db)
    req, _ = _request(client, as_, db, d)
    until = today() + timedelta(days=3)
    assert client.put("/api/me/availability", headers=as_("miriam"),
                      json={"until": until.isoformat(), "substitute_id": dvora.id}).status_code == 200
    db.expire_all()
    assert db.query(ApprovalDecision).filter_by(request_id=req.id).one().acting_id == dvora.id
    # סוף התקופה: המשימה מחזירה את הבקשה למרים
    with clock.frozen(datetime.combine(until + timedelta(days=1), time(9, 0))):
        res = approvals.tick(db)
        db.commit()
        assert res["rerouted"] >= 1
        db.expire_all()
        assert db.query(ApprovalDecision).filter_by(request_id=req.id).one().acting_id is None
        assert db.query(Notification).filter_by(user_id=miriam.id, kind="approval_returned", ref_id=req.id).count()
    db.query(ApprovalRequest).filter_by(id=req.id).update({"status": RequestStatus.cancelled})
    db.commit()


def test_substitute_of_substitute_follows_the_chain(db, no_availability):
    miriam, dvora, esther = (_user(db, u) for u in ("miriam", "dvora", "esther"))
    until = today() + timedelta(days=5)
    db.add(Availability(user_id=miriam.id, unavailable_until=until, substitute_id=dvora.id))
    db.add(Availability(user_id=dvora.id, unavailable_until=until, substitute_id=esther.id))
    db.commit()
    assert approvals.acting_for(db, miriam.id) == esther.id
    db.add(Availability(user_id=esther.id, unavailable_until=until, substitute_id=miriam.id))  # מעגל (נתונים ישנים)
    db.commit()
    assert approvals.acting_for(db, miriam.id) in (dvora.id, esther.id)  # לא נתקע בלולאה


# ======================= [076] עריכה ומחיקה לפני הפרסום =======================

def test_edit_pending_event_cancels_old_request_and_rechecks(client, as_, db, no_availability):
    d = _day(db)
    req, eid = _request(client, as_, db, d)
    free = _day(db)
    r = client.put(f"/api/events/{eid}", headers=as_("chana"), json=_body(db, "chana", free, confirm_load=True))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published"
    db.expire_all()
    assert db.get(ApprovalRequest, req.id).status == RequestStatus.cancelled
    assert db.query(Notification).filter_by(user_id=_user(db, "miriam").id, kind="approval_cancelled",
                                            ref_id=req.id).count() == 1


def test_edit_pending_event_into_another_clash_opens_new_request(client, as_, db, no_availability):
    d = _day(db)
    req, eid = _request(client, as_, db, d)
    d2 = _day(db)
    _publish(client, as_, db, "esther", d2)
    r = client.put(f"/api/events/{eid}", headers=as_("chana"),
                   json=_body(db, "chana", d2, send_request=True, confirm_load=True))
    out = r.json()
    assert out["status"] == "pending_approval" and out["request_id"] != req.id
    db.expire_all()
    assert db.get(ApprovalRequest, req.id).status == RequestStatus.cancelled
    new = db.get(ApprovalRequest, out["request_id"])
    assert {v.approver_id for v in new.decisions} == {_user(db, "esther").id}


def test_delete_draft_and_pending_by_owner_only(client, as_, db, no_availability):
    d = _day(db)
    req, eid = _request(client, as_, db, d)
    rid = req.id
    assert client.delete(f"/api/events/{eid}", headers=as_("miriam")).status_code == 403
    assert client.delete(f"/api/events/{eid}", headers=as_("talmida")).status_code == 403
    assert client.delete(f"/api/events/{eid}", headers=as_("chana")).status_code == 200
    db.expunge_all()
    assert db.get(Event, eid) is None and db.get(ApprovalRequest, rid) is None
    r = client.post("/api/events", headers=as_("chana"), json=_body(db, "chana", _day(db), draft=True))
    did = r.json()["event"]["id"]
    assert client.delete(f"/api/events/{did}", headers=as_("chana")).status_code == 200


# ======================= הרשאות לכל תפקיד =======================

ALL = ("talmida", "miriam", "bracha", "sara", "rivka", "hanhala")


@pytest.mark.parametrize("who", ALL)
def test_pending_and_mine_by_role(client, as_, who):
    for url, allowed in (("/api/approvals/pending", {"miriam", "bracha"}),
                         ("/api/approvals/mine", {"miriam", "bracha", "sara", "rivka"})):
        r = client.get(url, headers=as_(who))
        assert r.status_code == (200 if who in allowed else 403), (who, url, r.text)


def test_request_detail_vote_and_cancel_permissions(client, as_, db, no_availability):
    d = _day(db)
    req, _ = _request(client, as_, db, d)
    # צפייה: המבקשת, המאשרת, מזכירות; לא מרכזת אחרת, לא תלמידה, לא הנהלה
    for who, code in (("chana", 200), ("miriam", 200), ("sara", 200), ("rivka", 200), ("dvora", 403),
                      ("talmida", 403), ("hanhala", 403)):
        assert client.get(f"/api/approvals/{req.id}", headers=as_(who)).status_code == code, who
    # הצבעה: רק מרכזת שהבקשה ממתינה לה
    for who, code in (("talmida", 403), ("sara", 403), ("hanhala", 403), ("dvora", 403), ("chana", 403)):
        r = client.post(f"/api/approvals/{req.id}/vote", headers=as_(who), json={"decision": "approved"})
        assert r.status_code == code, (who, r.text)
    # ביטול: המבקשת (או מזכירה שמנהלת את האירוע בשמה); לא המאשרת, לא תלמידה, לא הנהלה
    for who in ("miriam", "talmida", "hanhala"):
        assert client.post(f"/api/approvals/{req.id}/cancel", headers=as_(who)).status_code == 403, who
    assert client.get("/api/approvals/999999", headers=as_("chana")).status_code == 404
    db.query(ApprovalRequest).filter_by(id=req.id).update({"status": RequestStatus.cancelled})
    db.commit()


def test_availability_permissions(client, as_, db, no_availability):
    for who in ("talmida", "sara", "hanhala"):
        r = client.put("/api/me/availability", headers=as_(who), json={"until": None})
        assert r.status_code == 403, who
    assert client.put("/api/me/availability", json={"until": None}).status_code == 401
