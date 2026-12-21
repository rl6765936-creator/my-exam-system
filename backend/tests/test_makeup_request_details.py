"""החלטה 1680: פרטים לפי עילה והערה בבקשת השלמה, באותה סכמה ואימות של בקשת דחייה (services/postpone_details)."""
import pytest

from app.clock import today
from app.models import MakeupRequest
from app.services.history import entries
from tests.test_makeup_placement import COORD, KODESH, SEC, STUDENT, _slot, _talmida_duty

FAMILY = {"simcha_type": "wedding", "date": "2026-12-30", "kinship": 2}


def _student_request(client, as_, db, **body):
    d = _talmida_duty(db)
    s = _slot(db)
    db.commit()
    r = client.post(f"/api/me/makeups/{d.id}/request", headers=as_(STUDENT), json={"slot_id": s.id, **body})
    db.expire_all()
    return d, r


def test_family_event_is_stored_exposed_to_student_and_coordinator_and_in_history(client, as_, db):
    d, r = _student_request(client, as_, db, reason="שמחה משפחתית", details={**FAMILY, "extra": "x"}, note="  מחוץ לעיר ")
    assert r.status_code == 200, r.text
    mr = db.get(MakeupRequest, r.json()["request_id"])
    assert mr.details == {"kind": "family_event", "simcha_type": "wedding", "date": "2026-12-30", "kinship": 2}
    assert mr.note == "מחוץ לעיר"
    card = next(c for c in client.get("/api/me/duties", headers=as_(STUDENT)).json()["cards"] if c["id"] == d.id)
    assert card["request_details"]["kinship"] == 2 and card["request_note"] == "מחוץ לעיר"
    queue = client.get("/api/makeup-requests/eligibility", headers=as_(COORD)).json()
    row = next(q for q in queue if q["id"] == mr.id)
    assert row["details"]["simcha_type"] == "wedding" and row["note"] == "מחוץ לעיר"
    h = entries(db, "makeup_request", mr.id)[0]
    assert "חתונה" in h.new_value["details"] and h.new_value["note"] == "מחוץ לעיר"


def test_illness_valid_and_dates_rules(client, as_, db):
    t = today().isoformat()
    d, r = _student_request(client, as_, db, reason="מחלה", details={"from": t, "to": t})
    assert r.status_code == 200, r.text
    assert db.get(MakeupRequest, r.json()["request_id"]).details == {"kind": "illness", "from": t, "to": t}
    for bad in ({"from": "2999-01-01"}, {"from": t, "to": "2999-01-01"}, {}, {"to": t}, {"from": "לא תאריך"}):
        _, r = _student_request(client, as_, db, reason="מחלה", details=bad)
        assert r.status_code == 400, bad


@pytest.mark.parametrize("bad_details", [
    {}, {**FAMILY, "simcha_type": "x"}, {"simcha_type": "other", "date": "2026-12-30", "kinship": 1},
    {"simcha_type": "brit", "kinship": 1}, {"simcha_type": "brit", "date": "2026-12-30"}, {**FAMILY, "kinship": 5},
])
def test_family_event_bad_details_are_400(client, as_, db, bad_details):
    _, r = _student_request(client, as_, db, reason="שמחה משפחתית", details=bad_details)
    assert r.status_code == 400, r.text


def test_other_reasons_take_note_only_and_details_are_ignored(client, as_, db):
    _, r = _student_request(client, as_, db, reason="אחר", reason_text="סיבה אישית", details=FAMILY, note="עוד משהו")
    assert r.status_code == 200, r.text
    mr = db.get(MakeupRequest, r.json()["request_id"])
    assert mr.details is None and mr.note == "עוד משהו" and mr.request_reason == "סיבה אישית"
    # "אחר" בלי טקסט עדיין חסום, גם עם הערה
    _, r = _student_request(client, as_, db, reason="אחר", note="הערה")
    assert r.status_code == 400


def test_note_limit_and_blank_note(client, as_, db):
    _, r = _student_request(client, as_, db, reason="אחר", reason_text="ד", note="ת" * 501)
    assert r.status_code == 400
    _, r = _student_request(client, as_, db, reason="אחר", reason_text="ד", note="ת" * 500)
    assert r.status_code == 200
    _, r = _student_request(client, as_, db, reason="אחר", reason_text="ד", note="   ")
    assert db.get(MakeupRequest, r.json()["request_id"]).note is None


def test_old_clients_without_details_still_work(client, as_, db):
    _, r = _student_request(client, as_, db, reason="מחלה")
    assert r.status_code == 200
    mr = db.get(MakeupRequest, r.json()["request_id"])
    assert mr.details is None and mr.note is None


def test_detail_kinds_come_from_the_server(client, as_, db):
    d = _talmida_duty(db)
    kinds = client.get("/api/me/duties", headers=as_(STUDENT)).json()["detail_kinds"]
    assert kinds["שמחה משפחתית"] == "family_event" and kinds["מחלה"] == "illness"
    sec = client.get(f"/api/makeup-requests/duties/{d.id}/slots", headers=as_(SEC)).json()
    assert sec["detail_kinds"] == kinds


def test_secretary_on_behalf_uses_same_validation_and_storage(client, as_, db):
    d = _talmida_duty(db)
    s = _slot(db)
    db.commit()
    url = f"/api/makeup-requests/duties/{d.id}/request"
    r = client.post(url, headers=as_(SEC), json={"slot_id": s.id, "reason": "שמחה משפחתית", "details": {"simcha_type": "brit"}})
    assert r.status_code == 400
    r = client.post(url, headers=as_(SEC), json={"slot_id": s.id, "reason": "שמחה משפחתית", "details": FAMILY, "note": "בשם התלמידה"})
    assert r.status_code == 200, r.text
    db.expire_all()
    mr = db.get(MakeupRequest, r.json()["request_id"])
    assert mr.details["kind"] == "family_event" and mr.note == "בשם התלמידה"


@pytest.mark.parametrize("who", [COORD, KODESH, SEC])
def test_only_the_student_can_use_the_student_endpoint(client, as_, db, who):
    d = _talmida_duty(db)
    r = client.post(f"/api/me/makeups/{d.id}/request", headers=as_(who),
                    json={"slot_id": 1, "reason": "שמחה משפחתית", "details": FAMILY, "note": "x"})
    assert r.status_code == 403


def test_student_cannot_use_the_secretary_endpoint(client, as_, db):
    d = _talmida_duty(db)
    r = client.post(f"/api/makeup-requests/duties/{d.id}/request", headers=as_(STUDENT),
                    json={"slot_id": 1, "reason": "מחלה", "details": {"from": today().isoformat()}})
    assert r.status_code == 403
