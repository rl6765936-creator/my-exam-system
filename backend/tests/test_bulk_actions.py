"""U9 (#448): פעולות על הרבה פריטים בבת אחת.

כל פריט עובר את הפעולה הבודדת בעסקה משלו: כשל בפריט אחד (הרשאה, מצב, יום מלא) לא מבטל את האחרים, ובתשובה
סיכום לכל פריט עם הסיבה. מגבלה של 200 פריטים בבקשה. ההרשאות של כל נקודת קצה נבדקות כאן לכל תפקיד.
"""
import pytest

from app.models import History, MakeupRequest, MRStatus, Notification, PostponeRequest, PostponeStatus
from app.services import bulk
from tests.test_makeup_placement import _duty as _placement_duty
from tests.test_makeup_placement import _slot, _student
from tests.test_makeup_requests import _duty, _open
from tests.test_postponements import _exam, _pending

STUDENT, COORD, OTHER_COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "esther", "bracha", "sara", "rivka", "leah"
ELIGIBILITY = "/api/makeup-requests/eligibility"
POSTPONE = "/api/postpone/bulk-decide"
ASSIGN = "/api/duties/bulk-assign"


def _by_id(res: dict) -> dict[int, dict]:
    return {r["id"]: r for r in res["results"]}


# ---------------- בקשות השלמה: הרחבה של "אישור המסומנות" ----------------

def test_eligibility_partial_approve_keeps_the_rest(client, as_, db):
    a, b = _open(db, _duty(db), _duty(db))
    theirs = _open(db, _duty(db, coord=OTHER_COORD))[0]
    r = client.post(ELIGIBILITY, headers=as_(COORD),
                    json={"ids": [a.id, theirs.id, b.id, 99999999], "approve": True, "partial": True})
    assert r.status_code == 200, r.text
    res = r.json()
    assert (res["done"], res["failed"]) == (2, 2)
    rows = _by_id(res)
    assert rows[a.id]["ok"] and rows[b.id]["ok"]
    assert rows[theirs.id]["reason"] == "הבקשה אינה במקצוע שלך"
    assert rows[99999999]["reason"] == "בקשה לא נמצאה"
    db.expire_all()
    assert db.get(MakeupRequest, a.id).status == MRStatus.awaiting_session_choice
    assert db.get(MakeupRequest, b.id).status == MRStatus.awaiting_session_choice
    assert db.get(MakeupRequest, theirs.id).status == MRStatus.awaiting_eligibility


def test_eligibility_partial_reject_with_one_reason_for_all(client, as_, db):
    a, b = _open(db, _duty(db), _duty(db))
    url = ELIGIBILITY
    # בלי נימוק: כל אחת נכשלת עם הסיבה, ושום דבר לא נדחה
    res = client.post(url, headers=as_(COORD), json={"ids": [a.id, b.id], "approve": False, "partial": True}).json()
    assert res["done"] == 0 and {x["reason"] for x in res["results"]} == {"דחייה מחייבת נימוק"}
    res = client.post(url, headers=as_(COORD),
                      json={"ids": [a.id, b.id], "approve": False, "note": "חסר אישור", "partial": True}).json()
    assert (res["done"], res["failed"]) == (2, 0)
    db.expire_all()
    for x in (a, b):
        assert db.get(MakeupRequest, x.id).status == MRStatus.eligibility_rejected
        h = (db.query(History).filter_by(entity_type="makeup_request", entity_id=x.id)
             .order_by(History.id.desc()).first())
        assert h.reason == "חסר אישור"
        assert db.query(Notification).filter_by(student_id=x.debt.student_id, kind="eligibility").count()
    # פעם שנייה: כבר טופלה – הסיבה מהפעולה הבודדת (409)
    res = client.post(url, headers=as_(COORD), json={"ids": [a.id], "approve": True, "partial": True}).json()
    assert res["failed"] == 1 and res["results"][0]["reason"]


def test_eligibility_without_partial_stays_all_or_nothing(client, as_, db):
    mine = _open(db, _duty(db))[0]
    theirs = _open(db, _duty(db, coord=OTHER_COORD))[0]
    assert client.post(ELIGIBILITY, headers=as_(COORD), json={"ids": [mine.id, theirs.id], "approve": True}).status_code == 403
    db.expire_all()
    assert db.get(MakeupRequest, mine.id).status == MRStatus.awaiting_eligibility


@pytest.mark.parametrize("who", [STUDENT, SUPER, MGMT])
def test_eligibility_partial_roles(client, as_, db, who):
    mine = _open(db, _duty(db))[0]
    r = client.post(ELIGIBILITY, headers=as_(who), json={"ids": [mine.id], "approve": True, "partial": True})
    if who == SUPER:  # מזכירה (rivka): 200, והבקשה נכשלת כי המרכזת לא התירה (R2)
        assert r.status_code == 200 and r.json()["failed"] == 1
    else:
        assert r.status_code == 403
    db.expire_all()
    assert db.get(MakeupRequest, mine.id).status == MRStatus.awaiting_eligibility


def test_limit_of_200(client, as_):
    r = client.post(ELIGIBILITY, headers=as_(COORD),
                    json={"ids": list(range(1, bulk.LIMIT + 2)), "approve": True, "partial": True})
    assert r.status_code == 400 and "200" in r.json()["message_he"]
    assert client.post(ELIGIBILITY, headers=as_(COORD), json={"ids": [], "approve": True, "partial": True}).status_code == 400


# ---------------- בקשות דחייה ----------------

def test_postpone_bulk_partial_failure(client, as_, db):
    e = _exam(db)
    r1, r2 = _pending(db, e, 0), _pending(db, e, 1)
    other = _pending(db, _exam(db, owner="chana"))
    res = client.post(POSTPONE, headers=as_(COORD), json={"ids": [r1.id, other.id, r2.id], "approve": True})
    assert res.status_code == 200, res.text
    out = res.json()
    assert (out["done"], out["failed"]) == (2, 1)
    assert _by_id(out)[other.id]["reason"] == "רק מרכזת המקצוע מחליטה על בקשת דחייה"
    db.expire_all()
    assert db.get(PostponeRequest, r1.id).status == PostponeStatus.approved
    assert db.get(PostponeRequest, r2.id).status == PostponeStatus.approved
    assert db.get(PostponeRequest, other.id).status == PostponeStatus.pending
    assert db.query(History).filter_by(entity_type="postpone", entity_id=r1.id, action="אושרה").count() == 1


def test_postpone_bulk_reject_needs_one_reason(client, as_, db):
    e = _exam(db)
    r1, r2 = _pending(db, e, 0), _pending(db, e, 1)
    out = client.post(POSTPONE, headers=as_(COORD), json={"ids": [r1.id, r2.id], "approve": False}).json()
    assert out["done"] == 0 and {x["reason"] for x in out["results"]} == {"דחייה מחייבת נימוק"}
    out = client.post(POSTPONE, headers=as_(COORD), json={"ids": [r1.id, r2.id], "approve": False, "note": "לא מוצדק"}).json()
    assert out["done"] == 2
    db.expire_all()
    for r in (r1, r2):
        assert db.get(PostponeRequest, r.id).status == PostponeStatus.rejected
        assert db.get(PostponeRequest, r.id).decision_note == "לא מוצדק"


@pytest.mark.parametrize("who,expected", [(STUDENT, 403), (MGMT, 403), (KODESH, 200), (SEC, 200)])
def test_postpone_bulk_roles(client, as_, db, who, expected):
    r = _pending(db, _exam(db))
    res = client.post(POSTPONE, headers=as_(who), json={"ids": [r.id], "approve": True})
    assert res.status_code == expected
    if expected == 200:  # לא המרכזת של המקצוע (ומזכירה שלא הותר לה): נכשלת, ולא משתנה
        assert res.json()["failed"] == 1
    db.expire_all()
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.pending


# ---------------- שיבוץ חובות ליום השלמה אחד ----------------

def test_assign_checks_free_space_per_student(client, as_, db):
    st = _student(db)
    d1, d2, d3 = (_placement_duty(db, st) for _ in range(3))
    foreign = _placement_duty(db, st, KODESH)  # מבחן שלא נכלל ביום הזה
    slot = _slot(db)
    db.commit()
    out = client.post(ASSIGN, headers=as_(SEC),
                      json={"ids": [d1.id, d2.id, d3.id, foreign.id], "slot_id": slot.id, "reason": "מחלה"})
    assert out.status_code == 200, out.text
    res = out.json()
    assert (res["done"], res["failed"]) == (2, 2)
    rows = _by_id(res)
    assert rows[d1.id]["result"] == "pending" and rows[d2.id]["ok"]
    assert "כבר יש לך" in rows[d3.id]["reason"]  # makeups.max_per_day
    assert "לא כולל את המבחן" in rows[foreign.id]["reason"]
    db.expire_all()
    assert db.query(MakeupRequest).filter_by(debt_id=d3.id).count() == 0
    assert db.query(MakeupRequest).filter_by(debt_id=d1.id, slot_id=slot.id).count() == 1


def test_assign_without_reason_fails_each(client, as_, db):
    d = _placement_duty(db, _student(db))
    slot = _slot(db)
    db.commit()
    res = client.post(ASSIGN, headers=as_(SEC), json={"ids": [d.id], "slot_id": slot.id}).json()
    assert res["failed"] == 1 and "סיבה" in res["results"][0]["reason"]


@pytest.mark.parametrize("who", [STUDENT, COORD, KODESH, MGMT])
def test_assign_roles(client, as_, db, who):
    d = _placement_duty(db, _student(db))
    slot = _slot(db)
    db.commit()
    r = client.post(ASSIGN, headers=as_(who), json={"ids": [d.id], "slot_id": slot.id, "reason": "מחלה"})
    assert r.status_code == 403
    assert db.query(MakeupRequest).filter_by(debt_id=d.id).count() == 0

