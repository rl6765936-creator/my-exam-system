"""R2 (#241): הגדרת מרכזת "המזכירות רשאיות לאשר בשמי", לפי סוג בקשה, והכניסה הראשונה.

מה נבדק: ההגדרה (ברירת מחדל, שמירה, בדיקת ערכים, היסטוריה), "כניסה ראשונה" פעם אחת בחשבון (ט62),
ואכיפה בשרת בכל ארבעת הסוגים: מזכירה מאשרת רק סוג שהמרכזת התירה, מיד (ט60), רק מאשרת ולא דוחה (ט61),
ההיסטוריה בשם המרכזת עם `typed_by` = המזכירה, והודעה למרכזת.
"""
import pytest

from datetime import datetime, time, timedelta

from app import clock
from app.models import (
    ApprovalDecision, Availability, CoordinatorPreference, Event, EventStatus, History, Notification, User,
)
from app.services import coordinator_prefs as cp
from tests.test_approvals import _day, _make_request_at, _request, _sd_free_week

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
    assert db.query(Notification).filter_by(user_id=miriam.id, kind="approval_by_secretary", ref_id=req.id).count() == 1


def test_conflict_with_two_coordinators_needs_both_to_allow(client, as_, db, no_availability):
    sun = _sd_free_week(db)
    with clock.frozen(datetime.combine(sun, time(8, 0))):
        req, _ = _request(client, as_, db, _day(db), others=("miriam", "esther"))
    _allow(client, as_, "miriam", ["conflict"])
    assert client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"),
                       json={"decision": "approved"}).status_code == 403
    _allow(client, as_, "esther", ["conflict"])
    r = client.post(f"/api/approvals/{req.id}/vote", headers=as_("sara"), json={"decision": "approved"})
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text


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
