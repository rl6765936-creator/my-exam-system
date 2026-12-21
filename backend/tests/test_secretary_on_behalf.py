"""R2 (#241): הגדרת מרכזת "המזכירות רשאיות לאשר בשמי", לפי סוג בקשה, והכניסה הראשונה.

מה נבדק: ההגדרה (ברירת מחדל, שמירה, בדיקת ערכים, היסטוריה), "כניסה ראשונה" פעם אחת בחשבון (ט62),
ואכיפה בשרת בכל ארבעת הסוגים: מזכירה מאשרת רק סוג שהמרכזת התירה, מיד (ט60), רק מאשרת ולא דוחה (ט61),
ההיסטוריה בשם המרכזת עם `typed_by` = המזכירה, והודעה למרכזת.
"""
import pytest

from datetime import datetime, time, timedelta

from app import clock
from app.services import makeup_placement as pl
from app.models import (
    ApprovalDecision, Availability, MakeupRequest, MRStatus, SlotChangeRequest, CoordinatorPreference, Debt, DebtReason, PostponeRequest, PostponeStatus, Event, EventStatus, History, Notification, User,
)
from app.services import coordinator_prefs as cp
from tests.test_approvals import _day, _make_request_at, _request, _sd_free_week
from tests.test_postponements import _decide as _decide_postpone
from tests.test_makeup_placement import _slot
from tests.test_postponements import _exam
from tests.test_postponements import _pending as _pending_postpone

URL = "/api/me/coordinator-settings"
KEY = "secretary.approve_on_behalf"
KINDS = ["conflict", "postpone", "eligibility", "makeup_change"]


@pytest.fixture(autouse=True)
def clean_prefs(db):
    yield
    db.rollback()
    db.query(CoordinatorPreference).delete()
    db.commit()


@pytest.fixture()
def no_availability(db):
    """אף מרכזת לא "לא זמינה" בתחילת הבדיקה ובסופה."""
    db.query(Availability).delete()
    db.commit()
    yield
    db.query(Availability).delete()
    db.commit()


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _item(client, as_, who="miriam"):
    r = client.get(URL, headers=as_(who))
    assert r.status_code == 200, r.text
    return next(x for x in r.json() if x["key"] == KEY), r.json()


def test_default_is_no_kind_and_four_kinds_are_offered(client, as_):
    item, all_items = _item(client, as_)
    assert item["value"] == [] and item["default"] == []
    assert item["kind"] == "multi"
    assert [c["value"] for c in item["choices"]] == KINDS
    assert all(x["key"] != "onboarding.done" for x in all_items)  # סימון הכניסה הראשונה לא מוצג כהגדרה


def test_save_kinds_records_history_and_rejects_bad_values(client, as_, db):
    r = client.put(URL, headers=as_("miriam"), json={"values": {KEY: ["postpone", "conflict"]}})
    assert r.status_code == 200, r.text
    assert next(x for x in r.json() if x["key"] == KEY)["value"] == ["conflict", "postpone"]  # בסדר הקבוע
    h = db.query(History).filter(History.entity_type == "user", History.entity_id == _user(db, "miriam").id,
                                 History.action.like("שינוי הגדרה אישית: %")).all()
    assert any(x.new_value == {"key": KEY, "value": ["conflict", "postpone"]} for x in h)
    for bad in (["nope"], "conflict", [1], None):
        assert client.put(URL, headers=as_("miriam"), json={"values": {KEY: bad}}).status_code == 422, bad
    assert client.put(URL, headers=as_("bracha"), json={"values": {KEY: []}}).status_code == 200


def test_first_login_flag_once_per_account_and_saves_choices(client, as_, db):
    me = client.get("/api/me", headers=as_("miriam")).json()
    assert me["coordinator_setup_needed"] is True
    assert client.get("/api/me", headers=as_("sara")).json()["coordinator_setup_needed"] is False
    r = client.post(f"{URL}/onboarding", headers=as_("miriam"), json={"values": {KEY: ["eligibility"]}})
    assert r.status_code == 200, r.text
    assert next(x for x in r.json() if x["key"] == KEY)["value"] == ["eligibility"]
    assert client.get("/api/me", headers=as_("miriam")).json()["coordinator_setup_needed"] is False
    assert cp.secretary_allowed(db, _user(db, "miriam"), "eligibility")
    assert not cp.secretary_allowed(db, _user(db, "miriam"), "postpone")
    # בחירה בלי לשנות כלום (ברירת המחדל) גם סוגרת את המסך
    assert client.post(f"{URL}/onboarding", headers=as_("bracha"), json={"values": {}}).status_code == 200
    assert client.get("/api/me", headers=as_("bracha")).json()["coordinator_setup_needed"] is False


def test_onboarding_only_for_coordinators(client, as_):
    for who in ("sara", "talmida", "leah"):
        assert client.post(f"{URL}/onboarding", headers=as_(who), json={"values": {}}).status_code in (401, 403), who


# ======================= התנגשות / הזזת מבחן (§8.2, שרשרת §6.1.2) =======================

def _allow(client, as_, who, kinds):
    r = client.put(URL, headers=as_(who), json={"values": {KEY: kinds}})
    assert r.status_code == 200, r.text


def test_conflict_secretary_cannot_approve_unless_coordinator_allowed_even_after_half_time(client, as_, db,
                                                                                         no_availability):
    sun = _sd_free_week(db)
    req, eid = _make_request_at(client, as_, db, datetime.combine(sun, time(8, 0)), _day(db))
    with clock.frozen(datetime.combine(sun + timedelta(days=1), time(9, 0))):  # עבר חצי הזמן: עדיין לא (ט60)
        assert client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"),
                           json={"decision": "approved"}).status_code == 403
        assert req.id not in [x["id"] for x in client.get("/api/approvals/pending", headers=as_("sara")).json()]
        assert not client.get(f"/api/approvals/{req.id}", headers=as_("sara")).json()["can_vote"]
    # הרשאה לסוג אחר לא מספיקה
    _allow(client, as_, "miriam", ["postpone", "eligibility", "makeup_change"])
    assert client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"),
                       json={"decision": "approved"}).status_code == 403


def test_conflict_secretary_approves_immediately_when_allowed_on_behalf_only_approve(client, as_, db,
                                                                                    no_availability):
    sun = _sd_free_week(db)
    req, eid = _make_request_at(client, as_, db, datetime.combine(sun, time(8, 0)), _day(db))
    _allow(client, as_, "miriam", ["conflict"])
    with clock.frozen(datetime.combine(sun, time(8, 30))):  # עוד לפני התזכורת
        out = client.get(f"/api/approvals/{req.id}", headers=as_("sara")).json()
        assert out["can_vote"] and out["approve_only"]
        assert req.id in [x["id"] for x in client.get("/api/approvals/pending", headers=as_("sara")).json()]
        assert client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"),
                           json={"decision": "rejected", "note": "לא"}).status_code == 403
        r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"), json={"decision": "approved"})
        assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    db.expire_all()
    assert db.get(Event, eid).status == EventStatus.published
    sara, miriam = _user(db, "sara"), _user(db, "miriam")
    h = db.query(History).filter_by(entity_type="approval", entity_id=req.id,
                                    action="אישור של המזכירות במקום המרכזת").one()
    assert h.actor_id == miriam.id and h.typed_by_id == sara.id and h.approver_id == sara.id
    assert db.query(ApprovalDecision).filter_by(request_id=req.id).one().recorded_by_id == sara.id
    assert db.query(Notification).filter_by(user_id=miriam.id, kind="approval_by_secretary", ref_type="approval",
                                    ref_id=req.id).count() == 1


def test_conflict_with_two_coordinators_secretary_approves_only_for_who_allowed(client, as_, db, no_availability):
    """ט890 (תשובות המרכזות 20.12; החלטה 1350): המזכירה מאשרת בשם מי שהתירה, והשאר מאשרות בעצמן."""
    sun = _sd_free_week(db)
    with clock.frozen(datetime.combine(sun, time(8, 0))):
        req, eid = _request(client, as_, db, _day(db), others=("miriam", "esther"))
    assert client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"),
                       json={"decision": "approved"}).status_code == 403  # אף אחת לא התירה
    _allow(client, as_, "miriam", ["conflict"])
    out = client.get(f"/api/approvals/{req.id}", headers=as_("sara")).json()
    assert out["can_vote"] and out["approve_only"]
    assert out["secretary_on_behalf"] == [_user(db, "miriam").full_name]
    assert req.id in [x["id"] for x in client.get("/api/approvals/pending", headers=as_("sara")).json()]
    r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"), json={"decision": "approved"})
    assert r.status_code == 200 and r.json()["status"] == "pending", r.text  # אסתר עוד לא אישרה
    db.expire_all()
    miriam, esther, sara = _user(db, "miriam"), _user(db, "esther"), _user(db, "sara")
    votes = {v.approver_id: v for v in db.query(ApprovalDecision).filter_by(request_id=req.id)}
    assert votes[miriam.id].decision == "approved" and votes[miriam.id].recorded_by_id == sara.id
    assert votes[esther.id].decision is None
    assert db.get(Event, eid).status == EventStatus.pending_approval
    h = db.query(History).filter_by(entity_type="approval", entity_id=req.id,
                                    action="אישור של המזכירות במקום המרכזת").one()
    assert h.actor_id == miriam.id and h.typed_by_id == sara.id
    assert db.query(Notification).filter_by(user_id=miriam.id, kind="approval_by_secretary", ref_id=req.id).count() == 1
    assert db.query(Notification).filter_by(user_id=esther.id, kind="approval_by_secretary", ref_id=req.id).count() == 0
    # אין עוד קול שהמזכירה רשאית לאשר: הכפתור נעלם, והבקשה יוצאת מהרשימה שלה
    out = client.get(f"/api/approvals/{req.id}", headers=as_("sara")).json()
    assert not out["can_vote"] and out["secretary_on_behalf"] == []
    assert req.id not in [x["id"] for x in client.get("/api/approvals/pending", headers=as_("sara")).json()]
    assert client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"),
                       json={"decision": "approved"}).status_code == 403
    # אסתר מאשרת בעצמה – ועכשיו הבקשה מתבצעת
    r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("esther"), json={"decision": "approved"})
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    db.expire_all()
    assert db.get(Event, eid).status == EventStatus.published


def test_conflict_secretary_partial_approval_on_home_names_who_allowed(client, as_, db, no_availability):
    sun = _sd_free_week(db)
    with clock.frozen(datetime.combine(sun, time(8, 0))):
        req, _ = _request(client, as_, db, _day(db), others=("miriam", "esther"))
    _allow(client, as_, "esther", ["conflict"])
    sec = next(x for x in client.get("/api/home/secretary", headers=as_("sara")).json()["sections"]
               if x["key"] == "overdue_requests")
    item = next(i for i in sec["items"] if i["id"] == req.id)
    assert item["data"]["on_behalf_of"] == [_user(db, "esther").full_name]


def test_conflict_secretary_overdue_list_on_home_follows_the_setting(client, as_, db, no_availability):
    sun = _sd_free_week(db)
    req, _ = _make_request_at(client, as_, db, datetime.combine(sun, time(8, 0)), _day(db))

    def ids():
        sec = next(x for x in client.get("/api/home/secretary", headers=as_("sara")).json()["sections"]
                   if x["key"] == "overdue_requests")
        return [i["id"] for i in sec["items"]]
    with clock.frozen(datetime.combine(sun + timedelta(days=1), time(9, 0))):
        assert req.id not in ids()
        _allow(client, as_, "miriam", ["conflict"])
        assert req.id in ids()


# ======================= בקשת דחייה של תלמידה (§6.1.4) =======================

def test_postpone_secretary_needs_the_kind_and_only_approves(client, as_, db):
    r = _pending_postpone(db, _exam(db))
    assert _decide_postpone(client, as_, "sara", r, approve=True).status_code == 403  # ברירת מחדל: לא
    _allow(client, as_, "miriam", ["conflict", "eligibility", "makeup_change"])
    assert _decide_postpone(client, as_, "sara", r, approve=True).status_code == 403  # סוג אחר לא מספיק
    _allow(client, as_, "miriam", ["postpone"])
    assert _decide_postpone(client, as_, "sara", r, approve=False, note="אין סיבה").status_code == 403  # ט61
    db.expire_all()
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.pending


def test_postpone_secretary_approves_in_coordinators_name_with_history_and_notice(client, as_, db):
    e = _exam(db)
    r = _pending_postpone(db, e)
    _allow(client, as_, "miriam", ["postpone"])
    assert _decide_postpone(client, as_, "chana", r, approve=True).status_code == 403  # מרכזת אחרת, מקצוע אחר
    out = _decide_postpone(client, as_, "sara", r, approve=True)
    assert out.status_code == 200, out.text
    db.expire_all()
    req = db.get(PostponeRequest, r.id)
    miriam, sara = _user(db, "miriam"), _user(db, "sara")
    assert req.status == PostponeStatus.approved and req.decided_by_id == miriam.id
    assert db.query(Debt).filter_by(student_id=req.student_id, event_id=e.id,
                                    reason=DebtReason.postponement_approved).count() == 1
    h = {x.action: x for x in db.query(History).filter_by(entity_type="postpone", entity_id=r.id).all()}
    assert h["אושרה"].actor_id == miriam.id and h["אושרה"].typed_by_id == sara.id
    on = h["אושר על ידי המזכירות בשם המרכזת"]
    assert on.actor_id == miriam.id and on.typed_by_id == sara.id and on.approver_id == sara.id
    assert db.query(Notification).filter_by(user_id=miriam.id, kind="approval_by_secretary", ref_type="postpone",
                                    ref_id=r.id).count() == 1


def test_postpone_coordinator_still_decides_herself_and_other_roles_stay_forbidden(client, as_, db):
    _allow(client, as_, "miriam", ["postpone"])
    r = _pending_postpone(db, _exam(db))
    for who in ("talmida", "leah"):
        assert _decide_postpone(client, as_, who, r, approve=True).status_code == 403, who
    assert _decide_postpone(client, as_, "miriam", r, approve=False, note="אין סיבה").status_code == 200


# ======================= זכאות להשלמה (§7.1.3) =======================

ELIG = "/api/makeup-requests/eligibility"
QUEUE = "/api/makeup-requests/on-behalf"


def _makeup_pending(db):
    from tests.test_makeup_placement import _pending as _mk_pending
    mr = _mk_pending(db)
    db.commit()
    return mr


def test_eligibility_secretary_sees_and_approves_only_when_allowed(client, as_, db):
    mr = _makeup_pending(db)
    assert mr.id not in [x["id"] for x in client.get(QUEUE, headers=as_("sara")).json()["eligibility"]]
    assert client.post(ELIG, headers=as_("sara"), json={"ids": [mr.id], "approve": True}).status_code == 403
    _allow(client, as_, "miriam", ["postpone", "conflict", "makeup_change"])
    assert mr.id not in [x["id"] for x in client.get(QUEUE, headers=as_("sara")).json()["eligibility"]]
    assert client.post(ELIG, headers=as_("sara"), json={"ids": [mr.id], "approve": True}).status_code == 403
    _allow(client, as_, "miriam", ["eligibility"])
    assert mr.id in [x["id"] for x in client.get(QUEUE, headers=as_("sara")).json()["eligibility"]]
    r = client.post(ELIG, headers=as_("sara"), json={"ids": [mr.id], "approve": False, "note": "לא"})
    assert r.status_code == 403  # ט61
    db.expire_all()
    assert db.get(MakeupRequest, mr.id).status == MRStatus.awaiting_eligibility


def test_eligibility_secretary_approval_is_recorded_in_coordinators_name(client, as_, db):
    mr = _makeup_pending(db)
    _allow(client, as_, "miriam", ["eligibility"])
    r = client.post(ELIG, headers=as_("sara"), json={"ids": [mr.id], "approve": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    miriam, sara = _user(db, "miriam"), _user(db, "sara")
    assert db.get(MakeupRequest, mr.id).status == MRStatus.placed
    assert db.get(MakeupRequest, mr.id).eligibility_by_id == miriam.id
    rows = db.query(History).filter_by(entity_type="makeup_request", entity_id=mr.id).all()
    placed = next(h for h in rows if h.action.startswith("סטטוס בקשה") and h.new_value == {"status": "placed"})
    assert placed.actor_id == miriam.id and placed.typed_by_id == sara.id
    on = next(h for h in rows if h.action == "אושר על ידי המזכירות בשם המרכזת")
    assert on.actor_id == miriam.id and on.typed_by_id == sara.id and on.approver_id == sara.id
    assert db.query(Notification).filter_by(user_id=miriam.id, kind="approval_by_secretary", ref_type="makeup_request",
                                    ref_id=mr.id).count() == 1


def test_eligibility_secretary_batch_needs_every_coordinator_to_allow(client, as_, db):
    from tests.test_makeup_placement import _pending as _mk_pending
    mine = _makeup_pending(db)
    theirs = _mk_pending(db, coord="bracha")
    db.commit()
    _allow(client, as_, "miriam", ["eligibility"])
    r = client.post(ELIG, headers=as_("sara"), json={"ids": [mine.id, theirs.id], "approve": True})
    assert r.status_code == 403
    db.expire_all()
    assert db.get(MakeupRequest, mine.id).status == MRStatus.awaiting_eligibility  # שום דבר לא נשמר


# ======================= שינוי או ביטול של יום השלמה (§7.1.8) =======================

def _change_request(db):
    mr = _makeup_pending(db)
    pl.decide(db, [mr], _user(db, "miriam"), True, None)
    pl.pick(db, mr, _slot(db), _user(db, "sara"))
    cr = pl.pending_change(db, mr)
    db.commit()
    assert cr is not None
    return mr, cr


def test_makeup_change_secretary_only_when_allowed_and_only_approves(client, as_, db):
    mr, cr = _change_request(db)
    url = f"/api/makeup-requests/changes/{cr.id}/decide"
    assert client.post(url, headers=as_("sara"), json={"approve": True}).status_code == 403
    _allow(client, as_, "miriam", ["eligibility"])
    assert client.post(url, headers=as_("sara"), json={"approve": True}).status_code == 403
    _allow(client, as_, "miriam", ["makeup_change"])
    assert client.post(url, headers=as_("sara"), json={"approve": False, "note": "לא"}).status_code == 403
    r = client.post(url, headers=as_("sara"), json={"approve": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    miriam, sara = _user(db, "miriam"), _user(db, "sara")
    assert db.get(SlotChangeRequest, cr.id).status == "approved" and db.get(SlotChangeRequest, cr.id).decided_by_id == miriam.id
    rows = db.query(History).filter_by(entity_type="makeup_request", entity_id=mr.id).all()
    done = next(h for h in rows if h.action == "אושרה החלפת היום")
    assert done.actor_id == miriam.id and done.typed_by_id == sara.id
    moved = next(h for h in rows if h.action.startswith("הוחלף יום ההשלמה"))
    assert moved.actor_id == miriam.id and moved.typed_by_id == sara.id
    on = next(h for h in rows if h.action == "אושר על ידי המזכירות בשם המרכזת")
    assert on.actor_id == miriam.id and on.typed_by_id == sara.id
    assert db.query(Notification).filter_by(user_id=miriam.id, kind="approval_by_secretary", ref_type="makeup_request",
                                    ref_id=mr.id).count() == 1


def test_makeup_change_other_roles_still_forbidden_with_permission(client, as_, db):
    mr, cr = _change_request(db)
    _allow(client, as_, "miriam", ["makeup_change", "eligibility"])
    url = f"/api/makeup-requests/changes/{cr.id}/decide"
    for who in ("talmida", "leah", "chana"):
        assert client.post(url, headers=as_(who), json={"approve": True}).status_code == 403, who


# ======================= מה המזכירה רואה =======================

def test_on_behalf_queue_shows_only_allowed_kinds(client, as_, db):
    mr = _makeup_pending(db)
    mr2, cr = _change_request(db)
    q = client.get(QUEUE, headers=as_("sara")).json()
    assert q == {"eligibility": [], "changes": []}
    _allow(client, as_, "miriam", ["eligibility"])
    q = client.get(QUEUE, headers=as_("sara")).json()
    assert mr.id in [x["id"] for x in q["eligibility"]] and q["changes"] == []
    _allow(client, as_, "miriam", ["makeup_change"])
    q = client.get(QUEUE, headers=as_("sara")).json()
    assert q["eligibility"] == []
    row = next(x for x in q["changes"] if x["id"] == cr.id)
    assert row["kind"] == "change" and row["student"] and row["event"] and row["new_slot"]
    for who in ("miriam", "talmida", "leah"):
        assert client.get(QUEUE, headers=as_(who)).status_code == 403, who


def test_postpone_list_marks_what_the_secretary_may_approve(client, as_, db):
    r = _pending_postpone(db, _exam(db))
    row = next(x for x in client.get("/api/postpone", headers=as_("sara")).json() if x["id"] == r.id)
    assert row["secretary_can_approve"] is False
    _allow(client, as_, "miriam", ["postpone"])
    row = next(x for x in client.get("/api/postpone", headers=as_("sara")).json() if x["id"] == r.id)
    assert row["secretary_can_approve"] is True
    row = next(x for x in client.get("/api/postpone", headers=as_("miriam")).json() if x["id"] == r.id)
    assert row["secretary_can_approve"] is False and row["can_decide"] is True  # רק למזכירה
    row = next(x for x in client.get("/api/postpone", headers=as_("sara")).json() if x["id"] == r.id)
    assert row["can_decide"] is False
