"""אירועי מערכת בין מודולים (TECH-08, אפיון טכנולוגי §2.3)."""
import dataclasses
from collections import defaultdict

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import Attendance, AttendanceResult, Debt, Event, History, ListStatus
from app.services import after_exam as ae
from app.services import attendance as att
from app.services import bus
from tests.conftest import login

# הטבלה ב-§2.3: אירוע → השדות שבחוזה
CONTRACTS = {
    "EventPublished": {"event", "actor", "notify_students"},
    "AttendanceListApproved": {"event", "results", "actor"},
    "AttendanceStatusCorrected": {"event", "result", "old_status", "actor"},
    "PostponementApproved": {"request", "actor"},
    "PostponementCancelled": {"request", "actor"},  # FIX16: דחייה מאושרת שבוטלה כי המבחן זז
    "EventDateChanged": {"event", "old_date", "new_date", "reason", "actor"},
    "EventCancelled": {"event", "reason", "actor"},
    "InstitutionCalendarChanged": {"dates", "before", "added_off", "actor", "was_off", "auto_move"},  # was_off: E7; auto_move: U15
    "GroupMembershipChanged": {"student", "joined", "left", "actor", "graduated"},  # graduated: R3 (ט120)
    "MakeupResultEntered": {"request", "result", "actor"},
    "DutyClosed": {"debt", "actor"},
    "DutyCreated": {"debt", "actor"},  # M4: שיבוץ אוטומטי של מי שלא עברה
    "MakeupSessionPublished": {"slot", "actor"},  # M4: שיבוץ אוטומטי ליום השלמה חדש
}


@pytest.fixture()
def temp_listener():
    """רישום מאזין זמני שמוסר בסוף הבדיקה."""
    added = []

    def _add(event_type, fn):
        bus.subscribe(event_type)(fn)
        added.append((event_type, fn))
        return fn
    yield _add
    for event_type, fn in added:
        bus._subs[event_type].remove(fn)


def test_all_events_defined_with_fields():
    assert {c.__name__ for c in bus.ALL_EVENTS} == set(CONTRACTS)
    for name, fields in CONTRACTS.items():
        cls = getattr(bus, name)
        assert issubclass(cls, bus.SystemEvent)
        assert {f.name for f in dataclasses.fields(cls)} == fields, name


def test_event_is_immutable_contract():
    ev = bus.DutyClosed(debt=None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        ev.debt = 1
    with pytest.raises(TypeError):
        bus.DutyClosed(debt=None, unknown=1)


def test_subscribe_and_publish_only_typed():
    with pytest.raises(TypeError):
        bus.subscribe("list_approved")
    with pytest.raises(TypeError):
        bus.publish(None, "list_approved")


def test_publish_calls_only_matching_listeners(monkeypatch, temp_listener):
    # בלי המאזינים האמיתיים (למשל board_import מאזין לביטול ולהזזה, E8): כאן נבדק רק הניתוב לפי סוג.
    # monkeypatch ראשון, כדי שיוחזר אחרון – אחרי ש-temp_listener הסיר את המאזינים הזמניים
    monkeypatch.setattr(bus, "_subs", defaultdict(list))
    got = []
    temp_listener(bus.EventCancelled, lambda db, ev: got.append(("cancelled", ev.reason)))
    temp_listener(bus.EventDateChanged, lambda db, ev: got.append(("moved", ev.reason)))
    bus.publish("DB", bus.EventCancelled(event=None, reason="x"))
    assert got == [("cancelled", "x")]


def test_existing_modules_listen_to_their_events():
    # מהטבלה: makeups מאזין לנוכחות, graduates לסגירת חובה, events לשיוך, conflicts ללוח המוסד
    for cls in (bus.AttendanceListApproved, bus.AttendanceStatusCorrected, bus.DutyClosed,
                bus.GroupMembershipChanged, bus.InstitutionCalendarChanged):
        assert bus.listeners(cls), cls.__name__


def _present_student(db, e):
    """משתתפת שנכחה – אותה מסמנים "לא עברה" ברשימת השלב השני (U1)."""
    r = (db.query(AttendanceResult).filter_by(event_id=e.id, attendance=Attendance.present)
         .order_by(AttendanceResult.id).first())
    return r.student


def _pending_list_event(db):
    """אירוע ש-enter_failed תקבל: בשלב "ממתינה לרשימת מי שלא עברה", נוכחות מלאה ומשתתפת אחת לפחות שנכחה.
    בסדר קבוע (id), כדי שהבחירה לא תהיה תלויה בסדר השורות במסד (FIX8 #208: נכשל ב-CI בלבד)."""
    candidates = (db.query(Event).filter(Event.list_status == ListStatus.pending)
                  .filter(Event.id.in_(db.query(AttendanceResult.event_id)
                                       .filter(AttendanceResult.attendance == Attendance.present)))
                  .order_by(Event.id).all())
    for e in candidates:
        res = att.results_for(db, e)
        if att.approval_of(db, e) is None and res and all(r.outcome != att.AttStatus.not_entered for r in res):
            return e
    return None


def test_listeners_run_in_same_transaction(temp_listener):
    db = SessionLocal()
    try:
        e = _pending_list_event(db)
        assert e is not None
        coord = ae.approver_for_list(db, e)
        seen = {}

        def spy(session, ev):
            seen["same_session"] = session is db
            # שינוי שעוד לא נשמר (commit) גלוי למאזין, וגם החובות שמאזין makeups יצר לפניו
            seen["status"] = session.get(Event, ev.event.id).list_status
            seen["debts"] = session.query(Debt).filter_by(event_id=ev.event.id).count()
        before = db.query(Debt).filter_by(event_id=e.id).count()
        temp_listener(bus.AttendanceListApproved, spy)
        ae.enter_failed(db, e, {_present_student(db, e).id}, coord)  # U1: שלב 2, עם אחת שלא עברה
        assert seen["same_session"] is True
        assert seen["status"] == ListStatus.approved
        assert seen["debts"] > before
    finally:
        db.rollback()
        db.close()


def test_failing_listener_rolls_back_whole_operation(temp_listener):
    db = SessionLocal()
    e = _pending_list_event(db)
    eid, old_status = e.id, e.list_status
    coord = ae.approver_for_list(db, e)
    failed_nid = _present_student(db, e).national_id
    debts = db.query(Debt).filter_by(event_id=eid).count()
    hist = db.query(History).filter_by(entity_type="event", entity_id=eid).count()
    db.close()

    def boom(session, ev):
        raise RuntimeError("listener failed")
    temp_listener(bus.AttendanceListApproved, boom)

    c = TestClient(app, raise_server_exceptions=False)
    r = c.post(f"/api/events/{eid}/results/failed", headers=login(c, coord.username),
               json={"national_ids": [failed_nid]})
    assert r.status_code == 500

    db = SessionLocal()
    try:
        assert db.get(Event, eid).list_status == old_status
        assert db.query(Debt).filter_by(event_id=eid).count() == debts  # גם מה שמאזין makeups יצר בוטל
        assert db.query(History).filter_by(entity_type="event", entity_id=eid).count() == hist
    finally:
        db.close()
