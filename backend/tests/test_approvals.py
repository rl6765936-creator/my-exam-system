"""בקשות אישור על התנגשות (Issue #154, E4): בקשה, מקרים מיוחדים, זמני תגובה, מחליפה ועריכה לפני פרסום.

עסקי §8.2, §5.1.1, §5.1.5 · טכנולוגי §4.4, §5.5, §6 · UML §10.2, BR-04–BR-06, ממצאים F4, F5, F6.

הבדיקות יוצרות אירועים בתאריכים רחוקים ונפרדים (`_day()`), כדי שלא יתנגשו בנתוני הדמו או זו בזו.
חנה (מחשבים) מתנגשת עם מרים (חינוך מיוחד), אסתר (הוראת אנגלית) ודבורה (גננות): יש תלמידות משותפות.
"""
import warnings
from datetime import date, datetime, time, timedelta
from itertools import count

import pytest
from sqlalchemy.exc import SAWarning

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
    return sd.add(today(), 450 + 2 * next(_counter))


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

def test_request_goes_to_every_affected_coordinator_on_screen_and_in_digest(client, as_, db, no_availability):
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
        # בקשה רגילה: בלי מייל מיד – היא מגיעה במייל היומי (הצעת האפיון 18.12 §5, החלטה 507)
        assert not _mails(db, u, _body(db, "chana", d)["title"]), u
    # והיא בסיכום היומי של המאשרת (אותה שאילתה של מסך הבית)
    from app.services import digest
    assert any(req.event.title in it.title for it in digest.collect(db, _user(db, "miriam")))


def _mails(db, username, title):
    return db.query(EmailOutbox).filter(EmailOutbox.to == f"{username}@example.org",
                                        EmailOutbox.subject.like(f"%{title}%")).all()


def test_urgent_request_mails_immediately_with_link(client, as_, db, no_availability):
    """דחופה (יומיים או פחות, או שסומנה): מייל מיד למרכזת שצריכה לאשר, עם קישור לדף הבקשה."""
    d = _day(db)
    req, _ = _request(client, as_, db, d, urgent=True)
    mails = _mails(db, "miriam", _body(db, "chana", d)["title"])
    assert mails and f"/approvals/{req.id}" in mails[0].html


@pytest.mark.parametrize("pref,mailed", [("immediate", True), ("now", True), ("digest", False), (None, False)])
def test_email_preference_values_for_regular_request(client, as_, db, no_availability, pref, mailed):
    """ט18: הלקוח שומר "immediate" ואב הטיפוס שמר "now" – שניהם "מיד". בלי בחירה / digest – רק בסיכום."""
    miriam = _user(db, "miriam")
    old = dict(miriam.settings or {})
    miriam.settings = {**{k: v for k, v in old.items() if k != "approval_email"},
                       **({"approval_email": pref} if pref else {})}
    db.commit()
    try:
        d = _day(db)
        _request(client, as_, db, d)
        assert bool(_mails(db, "miriam", _body(db, "chana", d)["title"])) is mailed
    finally:
        miriam.settings = old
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
    db.expire_all()
    if db.get(ApprovalRequest, req.id).status == RequestStatus.pending:
        # דבורה פרסמה בלי בקשה – הבדיקה החוזרת רצה כשמרים מאשרת
        r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("miriam"), json={"decision": "approved"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "cancelled"
    # אחרת: הבקשה של דבורה אושרה ראשונה ותפסה את היום, והבקשה של חנה חושבה מחדש מיד (recheck_others)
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


def test_cancel_on_behalf_records_the_real_canceller_as_typed_by(client, as_, db, no_availability):
    """FIX9: מזכירה שמבטלת בקשה של מרכזת נרשמת כמקלידה (typed_by); ההיסטוריה בשם המבקשת."""
    d = _day(db)
    req, eid = _request(client, as_, db, d)
    db.query(Event).filter_by(id=eid).update({"typed_by_id": _user(db, "sara").id})
    db.commit()
    assert client.post(f"/api/approvals/{req.id}/cancel", headers=as_("sara")).status_code == 200
    db.expire_all()
    assert db.get(ApprovalRequest, req.id).status == RequestStatus.cancelled
    h = db.query(History).filter_by(entity_type="approval", entity_id=req.id,
                                    action=approvals.CLOSE_TEXT[approvals.CANCELLED]).one()
    assert h.actor_id == _user(db, "chana").id
    assert h.typed_by_id == _user(db, "sara").id


def test_cancel_permission_by_role_on_an_event_made_on_behalf(client, as_, db, no_availability):
    d = _day(db)
    req, eid = _request(client, as_, db, d)
    db.query(Event).filter_by(id=eid).update({"typed_by_id": _user(db, "sara").id})
    db.commit()
    for who in ("talmida", "miriam", "dvora", "bracha", "leah"):
        assert client.post(f"/api/approvals/{req.id}/cancel", headers=as_(who)).status_code == 403, who
    assert client.post(f"/api/approvals/{req.id}/cancel").status_code == 401
    assert client.post(f"/api/approvals/{req.id}/cancel", headers=as_("rivka")).status_code == 200
    db.expire_all()
    h = db.query(History).filter_by(entity_type="approval", entity_id=req.id,
                                    action=approvals.CLOSE_TEXT[approvals.CANCELLED]).one()
    assert (h.actor_id, h.typed_by_id) == (_user(db, "chana").id, _user(db, "rivka").id)


def test_cancel_by_the_requester_herself_has_no_typed_by(client, as_, db, no_availability):
    d = _day(db)
    req, _ = _request(client, as_, db, d)
    assert client.post(f"/api/approvals/{req.id}/cancel", headers=as_("chana")).status_code == 200
    db.expire_all()
    h = db.query(History).filter_by(entity_type="approval", entity_id=req.id,
                                    action=approvals.CLOSE_TEXT[approvals.CANCELLED]).one()
    assert h.actor_id == _user(db, "chana").id
    assert h.typed_by_id in (None, h.actor_id)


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


def test_due_by_urgency_and_auto_urgent_two_days_or_less(db, client, as_, no_availability):
    sun = _sd_free_week(db)
    with clock.frozen(datetime.combine(sun, time(9, 0))):
        urgent, due = approvals.response_due(db, sun + timedelta(days=30), False)
        assert not urgent and due == datetime.combine(sun + timedelta(days=2), time(9, 0))  # 48 שעות
        urgent, due = approvals.response_due(db, sun + timedelta(days=30), True)
        assert urgent and due == datetime.combine(sun, time(21, 0))  # 12 שעות
        # המבחן בעוד יומיים (יומיים או פחות, approval.urgent_if_days_before = 2) – דחופה אוטומטית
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


def test_urgent_request_rerouted_to_substitute_is_mailed(client, as_, db, no_availability):
    """FIX27 (החלטות 507, 1002): בקשה דחופה שעוברת למחליפה נשלחת אליה גם במייל מיד, כמו ביצירת הבקשה."""
    dvora = _user(db, "dvora")
    d = _day(db)
    req, _ = _request(client, as_, db, d, urgent=True)
    title = _body(db, "chana", d)["title"]
    assert not _mails(db, "dvora", title)
    assert client.put("/api/me/availability", headers=as_("miriam"),
                      json={"until": (today() + timedelta(days=3)).isoformat(),
                            "substitute_id": dvora.id}).status_code == 200
    db.expire_all()
    assert db.query(Notification).filter_by(user_id=dvora.id, kind="approval_request", ref_id=req.id).count() == 1
    mails = _mails(db, "dvora", title)
    assert mails and f"/approvals/{req.id}" in mails[0].html
    db.query(ApprovalRequest).filter_by(id=req.id).update({"status": RequestStatus.cancelled})
    db.commit()


def test_regular_request_rerouted_to_substitute_is_not_mailed(client, as_, db, no_availability):
    """בקשה רגילה שעוברת למחליפה: רק בפעמון, והמייל בסיכום היומי (החלטה 507)."""
    dvora = _user(db, "dvora")
    d = _day(db)
    req, _ = _request(client, as_, db, d)
    assert client.put("/api/me/availability", headers=as_("miriam"),
                      json={"until": (today() + timedelta(days=3)).isoformat(),
                            "substitute_id": dvora.id}).status_code == 200
    db.expire_all()
    assert db.query(Notification).filter_by(user_id=dvora.id, kind="approval_request", ref_id=req.id).count() == 1
    assert not _mails(db, "dvora", _body(db, "chana", d)["title"])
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


def _back_notices(db, user: User, after: int) -> list[str]:
    return [n.title for n in db.query(Notification).filter(Notification.user_id == user.id,
                                                           Notification.kind == "back", Notification.id > after)]


def _last_notification_id(db) -> int:
    return db.query(Notification.id).order_by(Notification.id.desc()).limit(1).scalar() or 0


def test_back_from_absence_counts_only_decisions_of_this_absence(client, as_, db, no_availability):
    """FIX28 (§8.2 #2, BR-05): "בזמן שלא היית המחליפה החליטה ב-N" – רק החלטות מההיעדרות הנוכחית."""
    miriam, dvora = _user(db, "miriam"), _user(db, "dvora")
    until = today() + timedelta(days=5)
    approvals.set_availability(db, miriam, until, dvora.id)
    db.commit()
    req, _ = _request(client, as_, db, _day(db))
    assert client.post(f"/api/approvals/{req.id}/vote", headers=as_("dvora"),
                       json={"decision": "approved"}).status_code == 200
    db.expire_all()
    miriam = _user(db, "miriam")
    last = _last_notification_id(db)
    approvals.set_availability(db, miriam, None, None)  # חזרה ראשונה: החלטה אחת
    db.commit()
    assert _back_notices(db, miriam, last) == ["בזמן שלא היית המחליפה החליטה ב-1 עניינים"]
    # היעדרות שנייה, עם אותה מחליפה, שבה המחליפה לא החליטה בכלום
    approvals.set_availability(db, miriam, until, dvora.id)
    db.commit()
    last = _last_notification_id(db)
    approvals.set_availability(db, miriam, None, None)
    db.commit()
    assert _back_notices(db, miriam, last) == []


def test_new_absence_after_expired_one_does_not_count_old_decisions(client, as_, db, no_availability):
    """היעדרות שפגה בלי "חזרתי" ואחריה היעדרות חדשה: ההחלטות מהקודמת לא נספרות בחזרה."""
    miriam, dvora = _user(db, "miriam"), _user(db, "dvora")
    approvals.set_availability(db, miriam, today() + timedelta(days=1), dvora.id)
    db.commit()
    req, _ = _request(client, as_, db, _day(db))
    assert client.post(f"/api/approvals/{req.id}/vote", headers=as_("dvora"),
                       json={"decision": "approved"}).status_code == 200
    db.expire_all()
    miriam = _user(db, "miriam")
    later = today() + timedelta(days=3)  # ההיעדרות הראשונה כבר פגה
    with clock.frozen(datetime.combine(later, time(9, 0))):
        approvals.set_availability(db, miriam, later + timedelta(days=2), dvora.id)
        db.commit()
    with clock.frozen(datetime.combine(later, time(10, 0))):
        last = _last_notification_id(db)
        approvals.set_availability(db, miriam, None, None)
        db.commit()
    assert _back_notices(db, miriam, last) == []


def test_extending_absence_keeps_counting_from_its_start(client, as_, db, no_availability):
    """הארכת "לא זמינה עד" באמצע ההיעדרות לא מאפסת את הספירה."""
    miriam, dvora = _user(db, "miriam"), _user(db, "dvora")
    approvals.set_availability(db, miriam, today() + timedelta(days=3), dvora.id)
    db.commit()
    req, _ = _request(client, as_, db, _day(db))
    assert client.post(f"/api/approvals/{req.id}/vote", headers=as_("dvora"),
                       json={"decision": "approved"}).status_code == 200
    db.expire_all()
    miriam = _user(db, "miriam")
    approvals.set_availability(db, miriam, today() + timedelta(days=6), dvora.id)  # הארכה
    db.commit()
    last = _last_notification_id(db)
    approvals.set_availability(db, miriam, None, None)
    db.commit()
    assert _back_notices(db, miriam, last) == ["בזמן שלא היית המחליפה החליטה ב-1 עניינים"]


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

ALL = ("talmida", "miriam", "bracha", "sara", "rivka", "leah")


@pytest.mark.parametrize("who", ALL)
def test_pending_and_mine_by_role(client, as_, who):
    for url, allowed in (("/api/approvals/pending", {"miriam", "bracha", "sara", "rivka"}),
                         ("/api/approvals/mine", {"miriam", "bracha", "sara", "rivka"})):
        r = client.get(url, headers=as_(who))
        assert r.status_code == (200 if who in allowed else 403), (who, url, r.text)


def test_request_detail_vote_and_cancel_permissions(client, as_, db, no_availability):
    d = _day(db)
    req, _ = _request(client, as_, db, d)
    # צפייה: המבקשת, המאשרת, מזכירות; תפקיד-על; לא מרכזת אחרת, לא תלמידה
    for who, code in (("chana", 200), ("miriam", 200), ("sara", 200), ("rivka", 200), ("dvora", 403),
                      ("talmida", 403), ("leah", 200)):
        assert client.get(f"/api/approvals/{req.id}", headers=as_(who)).status_code == code, who
    # הצבעה: רק מרכזת שהבקשה ממתינה לה
    for who, code in (("talmida", 403), ("sara", 403), ("leah", 403), ("dvora", 403), ("chana", 403)):
        r = client.post(f"/api/approvals/{req.id}/vote", headers=as_(who), json={"decision": "approved"})
        assert r.status_code == code, (who, r.text)
    # ביטול: המבקשת (או מזכירה שמנהלת את האירוע בשמה); לא המאשרת, לא תלמידה, לא תפקיד-על
    for who in ("miriam", "talmida", "leah"):
        assert client.post(f"/api/approvals/{req.id}/cancel", headers=as_(who)).status_code == 403, who
    assert client.get("/api/approvals/999999", headers=as_("chana")).status_code == 404
    db.query(ApprovalRequest).filter_by(id=req.id).update({"status": RequestStatus.cancelled})
    db.commit()


def test_availability_permissions(client, as_, db, no_availability):
    for who in ("talmida", "sara", "leah"):
        r = client.put("/api/me/availability", headers=as_(who), json={"until": None})
        assert r.status_code == 403, who
    assert client.put("/api/me/availability", json={"until": None}).status_code == 401


def test_auto_urgent_follows_setting(db):
    """הסף מטבלת settings: עם 3 (הערך הישן) גם מבחן בעוד 3 ימי לימודים דחוף."""
    from app.models import Setting
    from app.services import app_settings
    sun = _sd_free_week(db)
    row = db.get(Setting, "approval.urgent_if_days_before")
    assert row.value == 2
    try:
        with clock.frozen(datetime.combine(sun, time(9, 0))):
            assert approvals.is_auto_urgent(db, sun + timedelta(days=2))
            assert not approvals.is_auto_urgent(db, sun + timedelta(days=3))
            app_settings.set_value(db, "approval.urgent_if_days_before", 3, _user(db, "rivka"))
            db.commit()
            assert approvals.is_auto_urgent(db, sun + timedelta(days=3))
    finally:
        row = db.get(Setting, "approval.urgent_if_days_before")
        row.value = 2
        db.commit()
        app_settings.invalidate()


# ======================= מזכירה מאשרת כשהמרכזת לא עונה (הצעת 18.12 §6.2) =======================

def test_pending_votes_serialize_without_null_lookup(client, as_, db, no_availability):
    """FIX8 #208: קול שעוד לא הוחלט (recorded_by_id ריק) לא מריץ db.get(User, None), ו-decided_by ריק."""
    req, _ = _request(client, as_, db, _day(db), others=("miriam", "esther"))
    db.expire_all()
    req = db.get(ApprovalRequest, req.id)
    assert all(v.recorded_by_id is None for v in req.decisions)
    with warnings.catch_warnings():
        warnings.simplefilter("error", SAWarning)
        out = approvals.request_out(db, req, _user(db, "chana"))
    assert [a["decided_by"] for a in out["approvers"]] == [None, None]


def test_secretary_may_approve_only_when_coordinator_allowed_it(client, as_, db, no_availability):
    sun = _sd_free_week(db)
    d = _day(db)
    req, eid = _make_request_at(client, as_, db, datetime.combine(sun, time(8, 0)), d)
    assert req.reminder_at == datetime.combine(sun + timedelta(days=1), time(8, 0))
    with clock.frozen(datetime.combine(sun, time(10, 0))):  # המרכזת לא התירה (ט60, R2): גם מיד וגם אחר כך – לא
        r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"), json={"decision": "approved"})
        assert r.status_code == 403, r.text
        assert req.id not in [x["id"] for x in client.get("/api/approvals/pending", headers=as_("sara")).json()]
        assert not client.get(f"/api/approvals/{req.id}", headers=as_("sara")).json()["can_vote"]
        sec = next(x for x in client.get("/api/home/secretary", headers=as_("sara")).json()["sections"]
                   if x["key"] == "overdue_requests")
        assert req.id not in [i["id"] for i in sec["items"]]
    client.put("/api/me/coordinator-settings", headers=as_("miriam"),
               json={"values": {"secretary.approve_on_behalf": ["conflict"]}})  # עכשיו היא התירה
    with clock.frozen(datetime.combine(sun + timedelta(days=1), time(9, 0))):
        assert req.id in [x["id"] for x in client.get("/api/approvals/pending", headers=as_("sara")).json()]
        out = client.get(f"/api/approvals/{req.id}", headers=as_("sara")).json()
        assert out["can_vote"] and out["approve_only"]
        sec = next(x for x in client.get("/api/home/secretary", headers=as_("sara")).json()["sections"]
                   if x["key"] == "overdue_requests")
        assert req.id in [i["id"] for i in sec["items"]]
        # דחייה – רק המרכזת
        r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"),
                        json={"decision": "rejected", "note": "לא"})
        assert r.status_code == 403
        r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"),
                        json={"decision": "approved", "note": "מרים לא ענתה בטלפון"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "approved"
    db.expire_all()
    assert db.get(Event, eid).status == EventStatus.published
    sara, miriam = _user(db, "sara"), _user(db, "miriam")
    h = db.query(History).filter_by(entity_type="approval", entity_id=req.id,
                                    action="אישור של המזכירות במקום המרכזת").one()
    assert h.approver_id == sara.id and h.actor_id == miriam.id and h.typed_by_id == sara.id
    assert h.new_value["on_behalf_of"] == miriam.full_name
    v = db.query(ApprovalDecision).filter_by(request_id=req.id).one()
    assert v.decision == "approved" and v.recorded_by_id == sara.id
    assert db.query(Notification).filter_by(user_id=miriam.id, kind="approval_by_secretary", ref_id=req.id).count() == 1
    out = client.get(f"/api/approvals/{req.id}", headers=as_("chana")).json()
    assert out["approvers"][0]["decided_by"] == sara.full_name


def test_secretary_may_approve_urgent_request_too(client, as_, db, no_availability):
    sun = _sd_free_week(db)
    d = _day(db)
    with clock.frozen(datetime.combine(sun, time(8, 0))):
        req, eid = _request(client, as_, db, d, urgent=True)
    assert req.urgent and req.reminder_at == datetime.combine(sun, time(14, 0))  # חצי מ-12 שעות
    client.put("/api/me/coordinator-settings", headers=as_("miriam"),
               json={"values": {"secretary.approve_on_behalf": ["conflict"]}})
    with clock.frozen(datetime.combine(sun, time(14, 30))):
        r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("rivka"), json={"decision": "approved"})
        assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Event, eid).status == EventStatus.published


def test_same_free_day_first_approved_takes_second_is_recomputed(client, as_, db, no_availability):
    """שתי מרכזות מבקשות באותו זמן להזיז לאותו יום: הראשונה שמאושרת תופסת, והשנייה עוברת מיד חישוב מחדש
    (הצעת האפיון 18.12 §6.2), בלי לחכות לקולות שלה: נוצרה לה התנגשות חדשה – היא מתבטלת, עם מועדים חלופיים.

    בנתוני הדמו רק לחנה יש תלמידות משותפות עם האחרות, ולכן: ביום היעד מבחן של מרים ומבחן של חנה (Y).
    חנה מבקשת להזיז לשם מבחן נוסף (X, צריך את מרים), ואסתר מבקשת להזיז לשם את שלה (צריך את חנה בגלל Y)."""
    x = _publish(client, as_, db, "chana", _day(db))
    e = _publish(client, as_, db, "esther", _day(db))
    target = _day(db)  # אחרי שני המבחנים: דחייה, לא הקדמה
    _publish(client, as_, db, "miriam", target)
    y_req, _ = _request(client, as_, db, target, others=())  # Y של חנה, מול מרים – מרים מאשרת
    assert client.post(f"/api/approvals/{y_req.id}/vote", headers=as_("miriam"),
                       json={"decision": "approved"}).status_code == 200
    reqs = {}
    for who, eid in (("chana", x), ("esther", e)):
        r = client.post(f"/api/events/{eid}/change-date", headers=as_(who),
                        json={"date": target.isoformat(), "reason": "הזזה", "send_request": True})
        assert r.json().get("status") == "pending", (who, r.status_code, r.json())
        reqs[who] = r.json()["request_id"]
    db.expire_all()
    first, second = db.get(ApprovalRequest, reqs["chana"]), db.get(ApprovalRequest, reqs["esther"])
    assert {v.approver.username for v in second.decisions} == {"chana"}
    r = client.post(f"/api/approvals/{first.id}/vote", headers=as_("miriam"), json={"decision": "approved"})
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    db.expire_all()
    second = db.get(ApprovalRequest, second.id)
    assert second.status == RequestStatus.cancelled and "נוצרה התנגשות חדשה" in (second.close_reason or "")
    assert db.get(Event, e).date != target
    n = db.query(Notification).filter_by(user_id=_user(db, "esther").id, kind="approval_stale",
                                         ref_id=second.id).one()
    assert "מועדים חלופיים" in n.body or "אין תאריך פנוי" in n.body
    # חנה (המאשרת של הבקשה השנייה) יודעת שהבקשה ירדה
    assert db.query(Notification).filter_by(user_id=_user(db, "chana").id, kind="approval_cancelled",
                                            ref_id=second.id).count() == 1
