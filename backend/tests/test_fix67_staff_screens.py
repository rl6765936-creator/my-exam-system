"""FIX67 (#350, סריקה 8): שדות "מה מותר" שהלקוח מציג לפיהם, ולוח העומס בעריכת אירוע.

- can_results / can_upload_form באירוע: אותו תנאי כמו GET /events/{id}/results וההעלאה של טופס ההשלמה.
- can_close בחובה: אותו תנאי כמו POST /duties/{id}/close, גם במבחן בלי מקצוע.
- exclude_event_id ב-load-map: האירוע הנערך לא נספר בעומס של עצמו.
"""
from contextlib import contextmanager

from app.models import Debt, Event, EventStatus, EventType, Specialization
from tests.test_clash_engine import _user
from tests.test_clash_in_form import COORD, _day, _miriam, fresh  # noqa: F401 – fixture

OTHER = "chana"  # מרכזת "מבני נתונים", לא של המקצוע של מרים
SEC = "sara"


@contextmanager
def _roles(db, username, roles):
    u = _user(db, username)
    old = list(u.roles)
    u.roles = roles
    db.commit()
    try:
        yield
    finally:
        u.roles = old
        db.commit()


def _published_exam_of_miriam(db) -> Event:
    miriam = _user(db, COORD)
    return db.query(Event).filter(Event.owner_id == miriam.id, Event.status == EventStatus.published,
                                  Event.type == EventType.internal_exam, Event.subject_id.isnot(None)).order_by(Event.id).first()


def test_event_flags_match_results_and_form_endpoints(client, as_, db):
    """מרכזת עם תפקיד-על באירוע של מקצוע אחר: צפייה מלאה, אבל בלי תוצאות ובלי העלאת טופס – כמו השרת."""
    e = _published_exam_of_miriam(db)
    with _roles(db, OTHER, ["coordinator", "super_role"]):
        out = client.get(f"/api/events/{e.id}", headers=as_(OTHER)).json()
        assert out["full"] is True
        assert out["can_results"] is False and out["can_upload_form"] is False
        assert client.get(f"/api/events/{e.id}/results", headers=as_(OTHER)).status_code == 403
    mine = client.get(f"/api/events/{e.id}", headers=as_(COORD)).json()
    assert mine["can_results"] is True and mine["can_upload_form"] is True
    sec = client.get(f"/api/events/{e.id}", headers=as_(SEC)).json()
    assert sec["can_results"] is True and sec["can_upload_form"] is True


def test_debt_can_close_without_subject_by_event_owner(client, as_, db):
    """חובה במבחן בלי מקצוע: בעלת המבחן רשאית לסגור (in_coordinator_scope), והשדה can_close אומר זאת."""
    miriam = _user(db, COORD)
    d = db.query(Debt).join(Debt.event).filter(Event.owner_id == miriam.id).order_by(Debt.id).first()
    assert d is not None
    old_subject, old_event_subject = d.subject_id, d.event.subject_id
    d.subject_id = None
    d.event.subject_id = None
    db.commit()
    try:
        rows = {x["id"]: x for x in client.get("/api/debts?status=all", headers=as_(COORD)).json()}
        assert rows[d.id]["subject"] is None and rows[d.id]["can_close"] is True
        sec = {x["id"]: x for x in client.get("/api/debts?status=all", headers=as_(SEC)).json()}
        assert sec[d.id]["can_close"] is False  # מזכירה לא סוגרת חובה (רק מרכזת)
    finally:
        d.subject_id, d.event.subject_id = old_subject, old_event_subject
        db.commit()


def test_load_map_excludes_edited_event(client, as_, db, fresh):  # noqa: F811
    d = _day(db, "2027-03-15")
    eid = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d)).json()["event"]["id"]
    spec = db.query(Specialization).filter_by(name="חינוך מיוחד").one()
    url = f"/api/conflicts/load-map?month=2027-03&group_type=specialization&group_id={spec.id}&type=internal_exam"

    def day(r):
        assert r.status_code == 200, r.text
        return next(x for x in r.json()["days"] if x["date"] == d.isoformat())

    assert day(client.get(url, headers=as_(COORD)))["score"] > 0
    without = day(client.get(f"{url}&exclude_event_id={eid}", headers=as_(COORD)))
    assert without["score"] == 0 and without["expected"] is None
    # רק מי שמנהלת את האירוע
    assert client.get(f"{url}&exclude_event_id={eid}", headers=as_(OTHER)).status_code == 403
