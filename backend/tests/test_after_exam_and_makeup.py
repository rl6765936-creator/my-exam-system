from datetime import datetime, time, timedelta

from app.clock import frozen, today
from app.models import (AttStatus, Debt, DebtStatus, Event, MakeupRequest, MakeupSlot, MRStatus, User)
from app.services import after_exam as ae
from app.services import digest
from app.services import makeup as mk
from app.services.school_calendar import SchoolDays
from tests.test_postponements import _exam, _pending


def test_approved_list_created_debts(db):
    assert db.query(Debt).filter(Debt.status.in_([DebtStatus.open, DebtStatus.in_progress])).count() > 0


def test_correction_cancels_debt(db):
    talmida = db.query(User).filter_by(username="talmida").one()
    # חובה שנוצרה מרשימת נוכחות (לא החובה של הבוגרת בנתוני הדמו, שאין לה שורת נוכחות)
    d = next(x for x in db.query(Debt).filter_by(status=DebtStatus.open).filter(
        Debt.reason == mk.DebtReason.absent, Debt.student_id != talmida.student_id).order_by(Debt.id)
        if any(r.student_id == x.student_id for r in ae.results_for(db, x.event)))
    e = d.event
    coord = ae.approver_for_list(db, e)
    # U1: לפני רשימת מי שלא עברה התיקון הוא ל"נכחה", ואחריה ל"עברה"
    fixed = AttStatus.passed if e.list_status.value == "approved" else AttStatus.present
    ae.set_attendance(db, e, d.student_id, fixed, coord, "manual")
    db.commit()
    db.refresh(d)
    assert d.status == DebtStatus.cancelled


def test_postpone_approved_makes_request_eligible(client, as_, db):
    # בקשה משלה: בהרצה מלאה בדיקות קודמות כבר מכריעות בבקשת הדמו היחידה (FIX12)
    r = _pending(db, _exam(db, days=25))
    res = client.post(f"/api/postpone/{r.id}/decide", headers=as_("miriam"), json={"approve": True})
    assert res.status_code == 200, res.text
    db.expire_all()
    d = db.query(Debt).filter_by(student_id=r.student_id, event_id=r.event_id).one()
    assert d.reason == mk.DebtReason.postponement_approved
    assert any(m.status == MRStatus.awaiting_session_choice for m in d.requests)


def test_full_makeup_flow(client, as_, db):
    talmida = db.query(User).filter_by(username="talmida").one()
    cards = client.get("/api/me/duties", headers=as_("talmida")).json()["cards"]
    # M4: "השלמה" – יום וסיבה בשלב אחד, והמרכזת מאשרת (בלי אישור שיבוץ של המזכירות)
    did = None
    for c in cards:
        if c["next_action"] != "request":
            continue
        slots = [s for s in client.get(f"/api/me/makeups/{c['id']}/slots", headers=as_("talmida")).json()
                 if not s["full"]]
        if slots:
            did = c["id"]
            break
    assert did, "יש חובה עם יום השלמה מתאים"
    r = client.post(f"/api/me/makeups/{did}/request", headers=as_("talmida"),
                    json={"slot_id": slots[0]["id"], "reason": "מחלה"})
    assert r.status_code == 200, r.text
    db.expire_all()
    mr = db.query(MakeupRequest).join(Debt).filter(Debt.id == did).order_by(MakeupRequest.id.desc()).first()
    assert mr.status == MRStatus.awaiting_eligibility and mr.slot_id == slots[0]["id"]
    coord = mr.debt.subject.coordinator.username
    r = client.post("/api/makeup-requests/eligibility", headers=as_(coord), json={"ids": [mr.id], "approve": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    mr = db.get(MakeupRequest, mr.id)
    assert mr.status == MRStatus.placed
    slot = db.get(MakeupSlot, mr.slot_id)
    mk.set_result(db, mr, "passed", db.query(User).filter_by(username="sara").one())
    db.commit()
    db.expire_all()
    assert db.get(Debt, did).status == DebtStatus.closed_passed
    assert talmida and slot


def test_digest_runs_over_demo_coordinators(db):
    # שעון מזויף ביום לימודים קבוע, כדי שהבדיקה לא תלויה ביום ההרצה (שבת או חג) ולא תתנגש בסיכום אמיתי מאותו יום
    day = SchoolDays(db).next_school_day(today() + timedelta(days=45))
    with frozen(datetime.combine(day, time(22, 5))):  # אחרי שעת הסיכום (ברירת מחדל 22:00, U2)
        res = digest.run_digest(db)
    db.commit()
    # מייל אחד לכל מרכזת ביום (משימה 015), גם ביום בלי פריטים (החלטה 142)
    assert 0 < res["sent"] <= len(digest.users_with(db, "coordinator"))
    assert res["items"] >= 0


def test_student_sees_only_her_events(client, as_, db):
    r = client.get("/api/me/events", headers=as_("talmida"))
    assert r.status_code == 200
    talmida = db.query(User).filter_by(username="talmida").one()
    ids = [e["id"] for e in r.json()["items"] if e.get("kind", "event") == "event"]
    for eid in ids[:5]:
        e = db.get(Event, eid)
        assert talmida.student_id in {p.student_id for p in e.participants}
