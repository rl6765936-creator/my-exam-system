"""V5 (החלטה 1592): פרטים לפי עילה בבקשת דחייה (שמחה משפחתית, מחלה) והערה אופציונלית לכל עילה."""
import pytest

from app.models import Notification, PostponeRequest, PostponeStatus
from app.services import home
from app.services import postponements as pp
from app.services import postpone_details as pd
from app.services.history import entries
from tests.test_postponements import COORD, OTHER_COORD, SEC, _decide, _exam, _pending, _submit, _user, _who

FAMILY = {"simcha_type": "wedding", "date": "2026-12-30", "kinship": 2}


def _req(db, r) -> PostponeRequest:
    db.expire_all()
    return db.get(PostponeRequest, r.json()["id"])


def test_mapping_is_in_one_place_and_covers_both_family_labels():
    assert pd.kind_for("שמחה משפחתית") == pd.kind_for("אירוע משפחתי") == pd.FAMILY_EVENT
    assert pd.kind_for("מחלה") == pd.ILLNESS
    assert pd.kind_for("צרכי הסמינר") is None and pd.kind_for("אחר") is None and pd.kind_for(None) is None


def test_family_event_valid_is_stored_with_history_and_unknown_keys_dropped(client, as_, db):
    e = _exam(db)
    _, u = _who(db, e)
    r = _submit(client, as_, u, e, reason="שמחה משפחתית", details={**FAMILY, "extra": "x"}, note="  יש עוד מבחן ביום אחרי ")
    assert r.status_code == 200, r.text
    req = _req(db, r)
    assert req.details == {"kind": "family_event", "simcha_type": "wedding", "date": "2026-12-30", "kinship": 2}
    assert req.note == "יש עוד מבחן ביום אחרי"
    h = entries(db, "postpone", req.id)[0]
    assert "חתונה" in h.new_value["details"] and "קרבה שנייה" in h.new_value["details"]


def test_family_event_with_the_new_label_and_other_type(client, as_, db, monkeypatch):
    monkeypatch.setattr(pp, "reasons", lambda db=None: ["שמחה משפחתית", "מחלה", "אחר"])
    e = _exam(db)
    _, u = _who(db, e)
    r = _submit(client, as_, u, e, reason="שמחה משפחתית",
                details={"simcha_type": "other", "simcha_other": "אירוסין", "date": "2026-12-30", "kinship": 1})
    assert r.status_code == 200, r.text
    assert _req(db, r).details["simcha_other"] == "אירוסין"
    # "שמחה משפחתית" ללא פרטים: חסום
    e2 = _exam(db)
    _, u2 = _who(db, e2)
    assert _submit(client, as_, u2, e2, reason="שמחה משפחתית").status_code == 400


@pytest.mark.parametrize("bad_details", [
    None, {}, {**FAMILY, "simcha_type": "x"}, {**FAMILY, "simcha_type": None},
    {"simcha_type": "other", "date": "2026-12-30", "kinship": 1},  # "אחר" בלי תיאור
    {"simcha_type": "other", "simcha_other": "ד" * 101, "date": "2026-12-30", "kinship": 1},
    {"simcha_type": "brit", "kinship": 1},  # בלי תאריך
    {"simcha_type": "brit", "date": "30/12/2026", "kinship": 1},
    {"simcha_type": "brit", "date": "2026-12-30"},  # בלי קרבה
    {**FAMILY, "kinship": 0}, {**FAMILY, "kinship": 5}, {**FAMILY, "kinship": "2"}, {**FAMILY, "kinship": True},
])
def test_family_event_missing_or_bad_is_400(client, as_, db, bad_details):
    e = _exam(db)
    _, u = _who(db, e)
    r = client.post("/api/me/postpone", headers=as_(u.username),
                    json={"event_id": e.id, "reason": "שמחה משפחתית", "details": bad_details})
    assert r.status_code == 400 and r.json()["message_he"], r.text
    assert db.query(PostponeRequest).filter_by(event_id=e.id).count() == 0


def test_illness_valid_with_and_without_to_date(client, as_, db):
    e = _exam(db)
    _, u = _who(db, e)
    r = _submit(client, as_, u, e, details={"from": "2026-12-01", "to": "2026-12-03"})
    assert r.status_code == 200, r.text
    assert _req(db, r).details == {"kind": "illness", "from": "2026-12-01", "to": "2026-12-03"}
    e2 = _exam(db)
    _, u2 = _who(db, e2)
    r2 = _submit(client, as_, u2, e2, details={"from": "2026-12-01", "to": ""})
    assert r2.status_code == 200 and _req(db, r2).details == {"kind": "illness", "from": "2026-12-01"}


@pytest.mark.parametrize("bad_details", [None, {}, {"to": "2026-12-03"}, {"from": "אתמול"},
                                         {"from": "2026-12-05", "to": "2026-12-03"}, {"from": "2026-12-01", "to": "x"},
                                         {"from": "2999-01-01"}, {"from": "2026-12-01", "to": "2999-01-01"}])
def test_illness_missing_or_bad_is_400(client, as_, db, bad_details):
    e = _exam(db)
    _, u = _who(db, e)
    r = client.post("/api/me/postpone", headers=as_(u.username),
                    json={"event_id": e.id, "reason": "מחלה", "details": bad_details})
    assert r.status_code == 400 and r.json()["message_he"], r.text


def test_other_reasons_need_no_details_but_may_have_a_note(client, as_, db):
    e = _exam(db)
    _, u = _who(db, e)
    r = _submit(client, as_, u, e, reason="התנגשות עם מבחן אחר", details={"from": "2026-12-01"}, note="מסיבה בסמינר")
    assert r.status_code == 200, r.text
    req = _req(db, r)
    assert req.details is None and req.note == "מסיבה בסמינר"  # פרטים של עילה אחרת לא נשמרים
    e2 = _exam(db)
    _, u2 = _who(db, e2)
    r2 = _submit(client, as_, u2, e2, reason="אחר", reason_text="נסיעה")
    assert r2.status_code == 200 and _req(db, r2).note is None


def test_note_is_optional_for_illness_too_and_limited_to_500(client, as_, db):
    e = _exam(db)
    _, u = _who(db, e)
    bad = _submit(client, as_, u, e, note="א" * 501)
    assert bad.status_code == 400 and "500" in bad.json()["message_he"]
    r = _submit(client, as_, u, e, note="א" * 500)
    assert r.status_code == 200 and len(_req(db, r).note) == 500


def test_old_request_without_details_still_works_everywhere(client, as_, db):
    e = _exam(db)
    st, u = _who(db, e)
    r = PostponeRequest(student_id=st.id, event_id=e.id, reason="מחלה", status=PostponeStatus.pending)
    db.add(r)
    db.commit()
    mine = client.get("/api/me/requests", headers=as_(u.username)).json()
    row = next(x for x in mine if x["id"] == r.id)
    assert row["details"] is None and row["note"] is None
    lst = client.get("/api/postpone", headers=as_(COORD)).json()
    assert next(x for x in lst if x["id"] == r.id)["details"] is None
    assert _decide(client, as_, COORD, r, approve=True).status_code == 200


def test_details_reach_student_and_coordinator_views_but_not_others(client, as_, db):
    e = _exam(db)
    st, u = _who(db, e)
    r = _submit(client, as_, u, e, reason="שמחה משפחתית", details=FAMILY, note="הנסיעה ארוכה")
    rid = r.json()["id"]
    mine = next(x for x in client.get("/api/me/requests", headers=as_(u.username)).json() if x["id"] == rid)
    assert mine["details"]["kinship"] == 2 and mine["note"] == "הנסיעה ארוכה"
    for who in (COORD, SEC):
        row = next(x for x in client.get("/api/postpone", headers=as_(who)).json() if x["id"] == rid)
        assert row["details"]["simcha_type"] == "wedding" and row["details"]["date"] == "2026-12-30"
        assert row["note"] == "הנסיעה ארוכה"
    assert rid not in [x["id"] for x in client.get("/api/postpone", headers=as_(OTHER_COORD)).json()]
    _, u2 = _who(db, e, 1)
    assert rid not in [x["id"] for x in client.get("/api/me/requests", headers=as_(u2.username)).json()]
    state = client.get(f"/api/me/events/{e.id}", headers=as_(u.username)).json()["postpone"]
    assert state["request"]["details"]["kinship"] == 2 and state["detail_kinds"]["אירוע משפחתי"] == "family_event"


def test_home_item_shows_details_and_note(db):
    e = _exam(db)
    r = _pending(db, e, reason="שמחה משפחתית", details=FAMILY, note="הערה למרכזת")
    coord = _user(db, COORD)
    item = next(i for i in home.p_postpone(db, coord, {coord.id}) if i["id"] == r.id)
    assert "חתונה" in item["subtitle"] and "הערה למרכזת" in item["subtitle"]


def test_approval_message_is_friendly_links_to_makeups_and_not_duplicated(client, as_, db):
    e = _exam(db)
    r = _pending(db, e)
    assert _decide(client, as_, COORD, r, approve=True).status_code == 200
    db.expire_all()
    ns = db.query(Notification).filter_by(ref_type="postpone", ref_id=r.id, kind="postpone_decision").all()
    assert len(ns) == 1
    assert ns[0].title.startswith("הבקשה אושרה") and ns[0].body == "הבקשה אושרה. אפשר לבחור יום השלמה"
    assert ns[0].link == "/me/makeups" and ns[0].action_label == "ההשלמות שלי"


def test_default_reasons_have_the_new_labels_and_same_day_needs_only_a_note(client, as_, db):
    from app.services import app_settings
    default = app_settings.REGISTRY["postponement.reasons"].default
    assert "שמחה משפחתית" in default and "אירוע משפחתי" not in default
    assert default.index("שני מבחנים באותו יום") < default.index("אחר")
    assert pd.kind_for("שמחה משפחתית") == pd.FAMILY_EVENT and pd.kind_for("שני מבחנים באותו יום") is None
    e = _exam(db)
    _, u = _who(db, e)
    r = client.post("/api/me/postpone", headers=as_(u.username), json={"event_id": e.id, "reason": "שני מבחנים באותו יום"})
    assert r.status_code == 200, r.text  # בלי פרטי חובה
    assert _req(db, r).details is None
    e2 = _exam(db)
    _, u2 = _who(db, e2)
    r2 = client.post("/api/me/postpone", headers=as_(u2.username),
                     json={"event_id": e2.id, "reason": "שני מבחנים באותו יום", "note": "המבחן השני בשעה 9"})
    assert r2.status_code == 200 and _req(db, r2).note == "המבחן השני בשעה 9"
