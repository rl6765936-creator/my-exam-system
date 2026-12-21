"""החלטה 1690: השלמה שאושרה ממתינה לתשלום במזכירות, ולא נרשמת עד שהמזכירה מסמנת "שולם".

הסטטוס approved_unpaid, המועד האחרון, התזכורת, השחרור האוטומטי, הרשימה של המזכירה, ההרשאות וההגדרות.
בבדיקות האלה התשלום נדרש (סימון `payment`), ובשאר הבדיקות הוא כבוי (conftest._no_makeup_payment).
"""
from datetime import datetime, time, timedelta

import pytest
from fastapi import HTTPException

from app.clock import frozen, today
from app.models import DebtReason, DebtStatus, History, MakeupRequest, MRStatus, Notification, Setting
from app.services import app_settings, jobs
from app.services import makeup as mk
from app.services import makeup_payment as pay
from app.services import makeup_placement as pl
from app.services import makeup_sessions as ms
from app.services.makeup_requests import duty_card
from tests.test_makeup_placement import (
    COORD, KODESH, MGMT, SEC, STUDENT, SUPER, _duty, _notes, _pending, _slot, _student, _user,
)

pytestmark = pytest.mark.payment


@pytest.fixture(autouse=True)
def _clean_unpaid():
    """בדיקות שעושות commit משאירות בקשות שממתינות לתשלום במסד. מבטלות אותן אחרי כל בדיקה, כדי שבדיקות אחרות
    (למשל מעבר מיגרציה קדימה ואחורה, שבו \"ממתינה לתשלום\" חוזרת ל\"שובצה\") לא יושפעו מהסדר."""
    yield
    from app.db import SessionLocal
    with SessionLocal() as s:
        s.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.approved_unpaid).update(
            {"status": MRStatus.cancelled, "slot_id": None, "payment_due_at": None})
        s.commit()

ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)


def _approved(db, **kw) -> MakeupRequest:
    mr = _pending(db, **kw)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    return mr


def _job(db, monkeypatch, at):
    monkeypatch.setattr(jobs, "_registry", {k: v for k, v in jobs._registry.items() if k == "makeups.payment_deadline"})
    run = jobs.run_job("makeups.payment_deadline", at=at)
    assert run.status == "ok", run.error
    db.expire_all()
    return run


def _actions(db, mid) -> list[str]:
    return [h.action for h in db.query(History).filter_by(entity_type="makeup_request", entity_id=mid).all()]


# ---------------- אישור: לא רשומה עד התשלום ----------------

def test_approval_waits_for_payment_and_is_not_registered(db):
    mr = _approved(db)
    assert mr.status == MRStatus.approved_unpaid
    assert mr.payment_due_at is not None and mr.paid_at is None
    assert today() <= mr.payment_due_at.date() < mr.slot.date  # המועד האחרון לפני יום ההשלמה
    # לא ברשימת היום, אבל המקום שמור לה (נספרת ביום)
    assert mr not in mk.slot_examinees(db, mr.slot)
    assert mr in mk.makeups_on_day(db, mr.debt.student_id, mr.slot.date)
    assert mk.active_request(mr.debt) is mr
    assert mr.placement_approved_by_id == _user(db, COORD).id
    db.rollback()


def test_one_notification_on_approval_and_the_card_carries_the_notice(db):
    mr = _approved(db)
    notes = _notes(db, mr.debt.student, "makeup_payment_due")
    assert len(notes) == 1 and "ממתינה לתשלום עד" in notes[0].title
    assert not _notes(db, mr.debt.student, "assigned")  # לא "שובצת"
    card = duty_card(db, mr.debt)
    assert card["status"] == "approved_unpaid" and card["next_action"] == "unpaid"
    assert card["payment"]["due_date"] == mr.payment_due_at.date().isoformat()
    assert card["slot"]["unpaid"] is True and card["slot"]["pending"] is False
    assert "call_date" not in card and "can_request_change" not in card
    db.rollback()


def test_board_shows_the_makeup_only_after_payment(db):
    """הלוח מציג רק השלמה רשומה: אושרה וממתינה לתשלום – לא מוצגת כמבחן שלה (וגם לא באפור, כמו בקשה ממתינה)."""
    from app.services import student_calendar as cal
    mr = _approved(db)
    st, day = mr.debt.student, mr.slot.date
    mine = lambda: [i for i in cal.board_items(db, st, day, day) if i["kind"] == "makeup_mine"]  # noqa: E731
    assert mine() == []
    pay.mark_paid(db, mr, _user(db, SEC))
    items = mine()
    assert len(items) == 1 and items[0]["id"] == f"mk-{mr.id}" and not items[0]["pending"]
    pay.undo_paid(db, mr, _user(db, SEC))
    assert mine() == []
    db.rollback()


def test_immediate_path_is_gated_too(db):
    """"דחייה מאושרת" לא צריכה אישור מרכזת, ובכל זאת ההשלמה נרשמת רק אחרי תשלום (אותו שער ב-_place)."""
    st = _student(db)
    d = _duty(db, st, reason=DebtReason.postponement_approved)
    slot = _slot(db)
    mr = mk.active_request(d)
    assert mr.status == MRStatus.awaiting_session_choice
    assert pl.pick(db, mr, slot, _user(db, SEC))["result"] == "unpaid"
    assert mr.status == MRStatus.approved_unpaid and mr.slot_id == slot.id
    assert _notes(db, st, "makeup_payment_due")
    db.rollback()


def test_pick_after_approval_without_day_is_gated(db):
    mr = _pending(db)
    mr.slot_id = None
    mk.set_mr_status(db, mr, MRStatus.awaiting_session_choice, _user(db, COORD))
    out = pl.pick(db, mr, _slot(db), _user(db, SEC))
    assert out["result"] == "unpaid" and mr.status == MRStatus.approved_unpaid
    assert mr.debt.status == DebtStatus.in_progress
    db.rollback()


def test_setting_off_registers_immediately(db, monkeypatch):
    monkeypatch.setattr(pay, "required", lambda db=None: False)
    mr = _approved(db)
    assert mr.status == MRStatus.placed and mr.payment_due_at is None
    db.rollback()


def test_due_date_follows_the_setting_and_stays_before_the_slot(db, monkeypatch):
    orig = app_settings.get
    monkeypatch.setattr(app_settings, "get",
                        lambda key, db=None: 2 if key == "makeups.payment_due_days" else orig(key, db))
    sec = _user(db, SEC)
    d1 = _duty(db, _student(db), reason=DebtReason.postponement_approved)
    pl.pick(db, mk.active_request(d1), _slot(db, days=10), sec)
    assert mk.active_request(d1).payment_due_at.date() <= today() + timedelta(days=2)
    d2 = _duty(db, _student(db), reason=DebtReason.postponement_approved)
    close = _slot(db, days=3)
    pl.pick(db, mk.active_request(d2), close, sec)
    assert mk.active_request(d2).payment_due_at.date() < close.date
    db.rollback()


# ---------------- המזכירה מסמנת "שולם" ----------------

def test_mark_paid_registers_and_notifies(db):
    mr = _approved(db)
    sara = _user(db, SEC)
    pay.mark_paid(db, mr, sara)
    assert mr.status == MRStatus.placed and mr.paid_by_id == sara.id and mr.paid_at is not None
    assert mr in mk.slot_examinees(db, mr.slot)
    assert _notes(db, mr.debt.student, "makeup_paid")
    assert any("סומן שולם" in a for a in _actions(db, mr.id))
    assert duty_card(db, mr.debt)["next_action"] == "assigned"
    with pytest.raises(HTTPException) as ei:  # לחיצה כפולה
        pay.mark_paid(db, mr, sara)
    assert ei.value.status_code == 409 and "כבר סומן" in ei.value.detail
    db.rollback()


def test_undo_only_the_same_day(db):
    mr = _approved(db)
    sara = _user(db, SEC)
    pay.mark_paid(db, mr, sara)
    assert pay.can_undo(mr)
    pay.undo_paid(db, mr, sara)
    assert mr.status == MRStatus.approved_unpaid and mr.paid_at is None
    assert any("בוטל סימון" in a for a in _actions(db, mr.id))
    pay.mark_paid(db, mr, sara)
    with frozen(datetime.combine(today() + timedelta(days=1), time(9))):
        assert not pay.can_undo(mr)
        with pytest.raises(HTTPException) as ei:
            pay.undo_paid(db, mr, sara)
        assert ei.value.status_code == 409
    db.rollback()


def test_cannot_mark_paid_something_that_does_not_wait_for_payment(db):
    mr = _pending(db)  # ממתינה לאישור המרכזת, לא לתשלום
    with pytest.raises(HTTPException) as ei:
        pay.mark_paid(db, mr, _user(db, SEC))
    assert ei.value.status_code == 409
    db.rollback()


# ---------------- שחרור אוטומטי ותזכורת ----------------

def test_release_after_the_deadline_with_fake_clock_and_idempotent(db, monkeypatch):
    mr = _approved(db)
    db.commit()
    mid, student = mr.id, mr.debt.student
    slot_date = mr.slot.date
    due = mr.payment_due_at.date()
    # ביום האחרון עצמו: עוד לא משתחרר
    _job(db, monkeypatch, datetime.combine(due, time(7)))
    assert db.get(MakeupRequest, mid).status == MRStatus.approved_unpaid
    # למחרת: משתחרר
    run = _job(db, monkeypatch, datetime.combine(due + timedelta(days=1), time(7)))
    assert run.result["released"] >= 1  # עוד בקשות מהדמו שהשתבצו ליום החדש (שיבוץ אוטומטי) משתחררות איתה
    mr = db.get(MakeupRequest, mid)
    assert mr.status == MRStatus.awaiting_session_choice and mr.slot_id is None and mr.payment_due_at is None
    assert mr.debt.status == DebtStatus.in_progress  # הזכאות נשמרת, והיא בוחרת יום מחדש
    assert not mk.makeups_on_day(db, student.id, slot_date)  # המקום פנוי
    released = db.query(Notification).filter(Notification.student_id == student.id,
                                             Notification.kind == "makeup_payment_released").all()
    assert len(released) == 1 and "המועד שוחרר כי לא שולם בזמן" in released[0].title
    assert sum(a.startswith("המקום שוחרר") for a in _actions(db, mid)) == 1
    # ריצה חוזרת: בלי שינוי ובלי הודעה כפולה
    run2 = _job(db, monkeypatch, datetime.combine(due + timedelta(days=2), time(7)))
    assert run2.result["released"] == 0
    assert db.query(Notification).filter(Notification.student_id == student.id,
                                         Notification.kind == "makeup_payment_released").count() == 1
    db.rollback()


def test_paid_is_never_released(db, monkeypatch):
    mr = _approved(db)
    pay.mark_paid(db, mr, _user(db, SEC))
    db.commit()
    mid, due = mr.id, mr.payment_due_at.date()
    _job(db, monkeypatch, datetime.combine(due + timedelta(days=3), time(7)))
    assert db.get(MakeupRequest, mid).status == MRStatus.placed


def test_single_reminder_two_days_before(db, monkeypatch):
    mr = _approved(db)
    assert mr.payment_reminded_at is None  # המועד רחוק: התזכורת בהמשך
    db.commit()
    mid, due = mr.id, mr.payment_due_at.date()
    _job(db, monkeypatch, datetime.combine(due - timedelta(days=3), time(7)))
    assert db.get(MakeupRequest, mid).payment_reminded_at is None
    run = _job(db, monkeypatch, datetime.combine(due - timedelta(days=2), time(7)))
    assert run.result["reminded"] >= 1
    again = _job(db, monkeypatch, datetime.combine(due - timedelta(days=1), time(7)))
    assert again.result["reminded"] == 0  # אידמפוטנטית: תזכורת אחת בלבד
    mr = db.get(MakeupRequest, mid)
    assert len(_notes(db, mr.debt.student, "makeup_payment_reminder")) == 1
    db.rollback()


def test_student_cancels_unpaid_and_slot_cancel_releases_it(db):
    mr = _approved(db)
    pl.withdraw(db, mr, _user(db, STUDENT), None)
    assert mr.status == MRStatus.cancelled and mr.debt.status == DebtStatus.open
    mr2 = _approved(db)
    ms.cancel_session(db, mr2.slot, "בוטל", _user(db, SEC))
    assert mr2.status == MRStatus.awaiting_session_choice and mr2.slot_id is None and mr2.payment_due_at is None
    db.rollback()


def test_cannot_switch_day_while_unpaid(db):
    mr = _approved(db)
    with pytest.raises(HTTPException) as ei:
        pl.pick(db, mr, _slot(db), _user(db, STUDENT))
    assert "ממתינה לתשלום" in ei.value.detail
    db.rollback()


# ---------------- API והרשאות ----------------

def test_api_unpaid_list_paid_and_undo_roles(client, as_, db):
    mr = _approved(db)
    db.commit()
    mid = mr.id
    for u in ALL:
        expect = 200 if u in (SEC, SUPER) else 403
        assert client.get("/api/makeup-payments/unpaid", headers=as_(u)).status_code == expect, u
    for u in (STUDENT, COORD, KODESH, MGMT):
        assert client.post(f"/api/makeup-payments/{mid}/paid", headers=as_(u)).status_code == 403, u
        assert client.post(f"/api/makeup-payments/{mid}/undo", headers=as_(u)).status_code == 403, u
    rows = client.get("/api/makeup-payments/unpaid", headers=as_(SEC)).json()["rows"]
    row = next(r for r in rows if r["request_id"] == mid)
    assert row["status"] == "unpaid" and row["student"] and row["due_date"] and row["days_left"] >= 0
    assert client.post("/api/makeup-payments/99999999/paid", headers=as_(SEC)).status_code == 404
    r = client.post(f"/api/makeup-payments/{mid}/paid", headers=as_(SEC))
    assert r.status_code == 200 and r.json()["status"] == "paid" and r.json()["can_undo"] is True
    assert client.post(f"/api/makeup-payments/{mid}/paid", headers=as_(SEC)).status_code == 409
    after = client.get("/api/makeup-payments/unpaid", headers=as_(SEC)).json()["rows"]
    assert mid not in {x["request_id"] for x in after}
    assert client.post(f"/api/makeup-payments/{mid}/undo", headers=as_(SEC)).status_code == 200
    assert client.post(f"/api/makeup-payments/{mid}/undo", headers=as_(SEC)).status_code == 409


def test_api_coordinator_status_is_read_only_and_in_scope(client, as_, db):
    mr = _approved(db)  # במקצוע של miriam
    db.commit()
    mine = {r["request_id"] for r in client.get("/api/makeup-payments/status", headers=as_(COORD)).json()["rows"]}
    other = {r["request_id"] for r in client.get("/api/makeup-payments/status", headers=as_(KODESH)).json()["rows"]}
    everything = {r["request_id"] for r in client.get("/api/makeup-payments/status", headers=as_(MGMT)).json()["rows"]}
    assert mr.id in mine and mr.id not in other and mr.id in everything
    assert client.get("/api/makeup-payments/status", headers=as_(SEC)).status_code == 403
    assert client.get("/api/makeup-payments/status", headers=as_(STUDENT)).status_code == 403


def test_api_coordinator_approval_leads_to_the_student_notice(client, as_, db):
    mr = _pending(db, st=_user(db, STUDENT).student)
    db.commit()
    r = client.post("/api/makeup-requests/eligibility", headers=as_(COORD), json={"ids": [mr.id], "approve": True})
    assert r.status_code == 200, r.text
    cards = client.get("/api/me/duties", headers=as_(STUDENT)).json()["cards"]
    card = next(c for c in cards if c["request_id"] == mr.id)
    assert card["status"] == "approved_unpaid" and card["payment"]["days_left"] >= 0
    assert card["status_label"] == "אושרה, ממתינה לתשלום במזכירות"


# ---------------- הגדרות ----------------

def test_settings_registered_with_defaults(db):
    assert app_settings.REGISTRY["makeups.payment_required"].default is True
    assert app_settings.REGISTRY["makeups.payment_due_days"].default == 7
    assert app_settings.REGISTRY["makeups.payment_due_days"].group == "השלמות"
    rows = {r.key: r.value for r in db.query(Setting).all()}
    assert rows["makeups.payment_required"] is True and rows["makeups.payment_due_days"] == 7
