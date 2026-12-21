"""FIX57 (#325): הודעה לבעלת האירוע כשהשותפה לקודש מבטלת או משנה תאריך, גבולות לשדות מספריים ולאורך שם,
ואירוע בשם מרכזת לא פעילה."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.clock import today
from app.main import app
from app.models import Event, EventStatus, HomeClass, Notification, Specialization, Subject, User
from app.services.auto_sync import _affected
from app.services.events import cancel_event
from app.services.home import two_weeks
from app.services.school_calendar import SchoolDays

c = TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _cancel_my_events(db):
    """האירועים של הקובץ לא נשארים בלוח, כדי שלא יתנגשו עם בדיקות אחרות."""
    yield
    db.rollback()
    db.query(Event).filter(Event.title.like("FIX57%")).update({"status": EventStatus.cancelled}, synchronize_session=False)
    db.commit()


def _day(db, n):
    return SchoolDays(db).next_school_day(today() + timedelta(days=n))


def _body(db, d, **kw):
    sid = db.query(Subject).filter_by(name="לקויות למידה").one().id
    spid = db.query(Specialization).filter_by(name="חינוך מיוחד").one().id
    b = {"type": "internal_exam", "title": "FIX57", "subject_id": sid, "group_type": "specialization",
         "group_id": spid, "date": d.isoformat(), "time": "09:00", "blocked_before": 0, "fixed": False,
         "confirm_load": True}
    b.update(kw)
    return b


def _new_notifs(db, user_id, after_id):
    db.expire_all()
    return db.query(Notification).filter(Notification.user_id == user_id, Notification.id > after_id).all()


def _last_id(db):
    n = db.query(Notification).order_by(Notification.id.desc()).first()
    return n.id if n else 0


def _kodesh_event(db, as_, days, title, **kw):
    hc = db.query(HomeClass).first()
    sid = db.query(Subject).filter_by(name="השקפה").one().id
    r = c.post("/api/events", headers=as_("pessi"),
               json=_body(db, _day(db, days), title=title, subject_id=sid, group_type="home_class", group_id=hc.id, **kw))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published", r.json()
    return r.json()["event"]["id"]


# ---------- 1. השותפה לקודש מבטלת או משנה תאריך ----------

def test_partner_cancel_notifies_owner_as_partner(db, as_):
    pessi = db.query(User).filter_by(username="pessi").one()
    eid = _kodesh_event(db, as_, 160, "FIX57 קודש ביטול")
    mark = _last_id(db)
    r = c.post(f"/api/events/{eid}/cancel", headers=as_("bracha"), json={"reason": "בדיקה"})
    assert r.status_code == 200, r.text
    kinds = [n.kind for n in _new_notifs(db, pessi.id, mark)]
    assert "kodesh_partner" in kinds
    assert "on_behalf" not in kinds
    titles = [n.title for n in _new_notifs(db, pessi.id, mark)]
    assert any("ביטלה" in t and "ברכה" in t for t in titles), titles
    # בהיסטוריה: בשם בעלת האירוע, ומי שפעלה בפועל רשומה כמי שהקלידה (כמו קודם)
    e = db.get(Event, eid)
    assert e.status.value == "cancelled"


def test_partner_change_date_notifies_owner_as_partner(db, as_):
    pessi = db.query(User).filter_by(username="pessi").one()
    eid = _kodesh_event(db, as_, 165, "FIX57 קודש תאריך", postponable=True)
    e = db.get(Event, eid)
    new_date = SchoolDays(db).add(e.date, 1)
    mark = _last_id(db)
    r = c.post(f"/api/events/{eid}/change-date", headers=as_("bracha"),
               json={"date": new_date.isoformat(), "reason": "בדיקה"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published", r.json()
    kinds = [n.kind for n in _new_notifs(db, pessi.id, mark)]
    assert "kodesh_partner" in kinds
    assert "on_behalf" not in kinds


def test_secretary_cancel_still_on_behalf(db, as_):
    """מזכירה שמבטלת בשם מרכזת: ההודעה "... ביטלה בשמך" נשארת, ומאז #260 עם השם שלה (החלטה 1581)."""
    miriam = db.query(User).filter_by(username="miriam").one()
    r = c.post("/api/events", headers=as_("sara"),
               json=_body(db, _day(db, 170), title="FIX57 מזכירה", on_behalf_of=miriam.id))
    assert r.status_code == 200, r.text
    eid = r.json()["event"]["id"]
    mark = _last_id(db)
    r = c.post(f"/api/events/{eid}/cancel", headers=as_("sara"), json={"reason": "בדיקה"})
    assert r.status_code == 200, r.text
    titles = [n.title for n in _new_notifs(db, miriam.id, mark) if n.kind == "on_behalf"]
    assert titles and titles[0].startswith("שרה גבאי ביטלה בשמך"), titles


def test_other_coordinator_cancel_is_by_her_name(db, as_):
    """מרכזת שקיבלה את המקצוע מבטלת אירוע של מרכזת אחרת: "בשמך" עם שמה, ולא "מזכירה"."""
    miriam = db.query(User).filter_by(username="miriam").one()
    dvora = db.query(User).filter_by(username="dvora").one()
    r = c.post("/api/events", headers=as_("miriam"), json=_body(db, _day(db, 180), title="FIX57 מרכזת אחרת"))
    assert r.status_code == 200, r.text
    e = db.get(Event, r.json()["event"]["id"])
    mark = _last_id(db)
    cancel_event(db, e, "בדיקה", miriam, typed_by=dvora)
    db.commit()
    titles = [n.title for n in _new_notifs(db, miriam.id, mark) if n.kind == "on_behalf"]
    assert titles == [f"{dvora.full_name} ביטלה בשמך: FIX57 מרכזת אחרת"]


# ---------- 2. מספר גדול מדי: 400 ולא 500 ----------

@pytest.mark.parametrize("field,extra", [
    ("blocked_before", {}),
    ("blocked_after", {}),
    ("duration_minutes", {}),
    ("max_postpone_days", {"postponable": True}),
    ("max_advance_days", {"allow_advance": True}),
])
def test_huge_number_is_400(db, as_, field, extra):
    r = c.post("/api/events", headers=as_("miriam"), json=_body(db, _day(db, 151), **extra, **{field: 3_000_000_000}))
    assert r.status_code == 400, r.text
    assert r.json()["message_he"]


def test_huge_duration_in_details_is_400(db, as_):
    r = c.post("/api/events", headers=as_("miriam"), json=_body(db, _day(db, 172), title="FIX57 משך"))
    assert r.status_code == 200, r.text
    eid = r.json()["event"]["id"]
    r = c.patch(f"/api/events/{eid}/details", headers=as_("miriam"), json={"duration_minutes": 3_000_000_000})
    assert r.status_code == 400, r.text


# ---------- 3. שם ארוך: 400 ולא 500, ורווחים בקצוות יורדים ----------

def test_long_title_is_400(db, as_):
    r = c.post("/api/events", headers=as_("miriam"), json=_body(db, _day(db, 150), title="א" * 201))
    assert r.status_code == 400, r.text
    assert "200" in r.json()["message_he"]


def test_long_teacher_name_is_400(db, as_):
    r = c.post("/api/events", headers=as_("miriam"), json=_body(db, _day(db, 150), teacher_name="ב" * 201))
    assert r.status_code == 400, r.text


def test_title_is_stripped(db, as_):
    r = c.post("/api/events", headers=as_("miriam"), json=_body(db, _day(db, 174), title="  FIX57 רווחים  ", draft=True))
    assert r.status_code == 200, r.text
    assert r.json()["event"]["title"] == "FIX57 רווחים"


def test_long_title_in_details_is_400(db, as_):
    r = c.post("/api/events", headers=as_("miriam"), json=_body(db, _day(db, 176), title="FIX57 שם"))
    assert r.status_code == 200, r.text
    eid = r.json()["event"]["id"]
    r = c.patch(f"/api/events/{eid}/details", headers=as_("miriam"), json={"title": "א" * 201})
    assert r.status_code == 400, r.text


# ---------- 4. אירוע בשם מרכזת לא פעילה ----------

def test_secretary_on_behalf_of_inactive_is_400(db, as_):
    m = db.query(User).filter_by(username="dvora").one()
    m.active = False
    db.commit()
    try:
        sid = db.query(Subject).filter_by(name="התפתחות הילד").one().id
        spid = db.query(Specialization).filter_by(name="גננות").one().id
        b = _body(db, _day(db, 153), subject_id=sid, group_id=spid, on_behalf_of=m.id)
        r = c.post("/api/events", headers=as_("sara"), json=b)
        assert r.status_code == 400, r.text
        assert r.json()["message_he"] == "יש לבחור מרכזת"
        r = c.get(f"/api/participant-candidates?event_type=internal_exam&on_behalf_of={m.id}", headers=as_("sara"))
        assert r.status_code == 400, r.text
    finally:
        m.active = True
        db.commit()


# ---------- 5. מספר ימים חסומים עצום שעובר את גבול המסד: מסך הבית והסנכרון לא נתקעים ----------

def test_huge_blocked_days_do_not_break_home(db, as_):
    """ערך שנכנס ל-INTEGER נשמר (אין גבול עסקי, ט113). מסך הבית לא סופר יום-יום עד שנת 1."""
    r = c.post("/api/events", headers=as_("miriam"), json=_body(db, _day(db, 178), title="FIX57 חסומים"))
    assert r.status_code == 200, r.text
    e = db.get(Event, r.json()["event"]["id"])
    old_date = e.date
    e.date = _day(db, 3)
    e.blocked_before = e.blocked_after = 2
    db.commit()
    miriam = db.query(User).filter_by(username="miriam").one()
    try:
        few = {d["date"] for d in two_weeks(db, miriam)["days"] if d["blocked"]}
        sd = SchoolDays(db)
        assert {sd.add(e.date, n).isoformat() for n in (1, 2)} <= few
        e.blocked_before = e.blocked_after = 4_000_000
        db.commit()
        r = c.get("/api/home/coordinator", headers=as_("miriam"))
        assert r.status_code == 200, r.text
        days = r.json()["board"]["days"]
        assert all(d["blocked"] for d in days if d["school_day"] and d["date"] != e.date.isoformat())
    finally:
        e.date, e.blocked_before, e.blocked_after = old_date, 0, 0
        db.commit()


def test_affected_matches_blocked_range_and_accepts_huge_numbers(db):
    """_affected: אותה תוצאה כמו טווח הימים החסומים (sd.add), וגם במספר עצום אין חריגה."""
    sd = SchoolDays(db)
    d = _day(db, 40)
    for n in (1, 2, 6):
        ev = Event(date=d, blocked_before=n, blocked_after=n)
        lo, hi = sd.add(d, -n), sd.add(d, n)
        for k in range(-15, 16):
            day = d + timedelta(days=k)
            assert _affected(ev, {day}, [sd]) == (lo <= day <= hi), (n, k)
    ev = Event(date=d, blocked_before=2_000_000_000, blocked_after=0)
    assert _affected(ev, {d - timedelta(days=30)}, [sd])
    assert not _affected(ev, {d + timedelta(days=1)}, [sd])
