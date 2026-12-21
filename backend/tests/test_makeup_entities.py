"""חובות ובקשות השלמה: ישויות וכללי מעבר (משימה 022; טכנולוגי §4.6, §5.6; UML §10.4, §10.5, §12).

הטבלאות המצופות כאן נכתבו מחדש מתוך התרשימים, ולא מועתקות מהקוד, כדי שהבדיקה תתפוס סטייה מהם.
"""
import os
from datetime import time, timedelta

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.clock import today
from app.models import (
    Debt, DebtReason, DebtStatus, Event, EventStatus, ExceptionRequest, History, InvalidMakeupTransition,
    MakeupRequest, MakeupSlot, MRStatus, SlotStatus, Student, User, can_transition_duty, can_transition_request,
    can_transition_session,
)
from app.services import makeup as mk
from app.services import makeup_placement as placement

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D, R, S = DebtStatus, MRStatus, SlotStatus

# ---------- התרשימים ----------

DUTY_ALLOWED = {  # UML §10.4
    None: {D.open},
    D.open: {D.in_progress, D.closed_manual, D.cancelled},
    D.in_progress: {D.open, D.closed_passed, D.closed_manual, D.cancelled},
    D.closed_passed: {D.in_progress},  # M5 (החלטה 710): תיקון תוצאה שגויה פותח את החובה מחדש
    D.closed_manual: set(), D.cancelled: set(),
}
ACTIVE = {R.awaiting_eligibility, R.awaiting_session_choice, R.approved_unpaid, R.placed}
REQUEST_ALLOWED = {  # UML §10.5 אחרי M4 (החלטה 311): בקשה בשלב אחד, אישור המרכזת משבץ, בלי אישור מזכירה וחריגה
    None: {R.awaiting_eligibility, R.awaiting_session_choice, R.placed, R.approved_unpaid},
    R.awaiting_eligibility: {R.eligibility_rejected, R.awaiting_session_choice, R.placed, R.approved_unpaid, R.expired,
                             R.cancelled},
    R.awaiting_session_choice: {R.placed, R.approved_unpaid, R.cancelled},
    R.approved_unpaid: {R.placed, R.awaiting_session_choice, R.cancelled},  # החלטה 1690: שולם / שוחרר / בוטל
    R.awaiting_exception: set(), R.awaiting_placement: set(),  # לא בשימוש מאז M4
    R.placed: {R.passed, R.failed, R.no_show, R.awaiting_session_choice, R.approved_unpaid, R.cancelled},
    R.no_show: {R.awaiting_session_choice},
    R.eligibility_rejected: set(), R.cancelled: set(), R.expired: set(),
    R.passed: {R.placed}, R.failed: {R.placed},  # M5 (החלטה 710): חזרה לשובצה רק בתיקון תוצאה
}
SESSION_ALLOWED = {  # עסקי §10: פורסם / שונה / בוטל / התקיים – ממתין לתוצאות / הושלם
    None: {S.published},
    S.published: {S.changed, S.cancelled, S.held, S.completed},
    S.changed: {S.cancelled, S.held, S.completed},
    S.held: {S.completed},
    S.cancelled: set(), S.completed: set(),
}


def _at(cls, status):
    """אובייקט שכבר נמצא בסטטוס מסוים (כמו שורה שנטענה מהמסד), בלי לעבור במכונת המצבים."""
    from sqlalchemy.orm.attributes import set_committed_value
    obj = cls()
    if status is not None:
        set_committed_value(obj, "status", status)
    return obj


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


@pytest.fixture()
def tx(db):
    """בדיקה שכותבת רק בטרנזקציה שלה – מתבטלת בסוף."""
    yield db
    db.rollback()


def _fresh_duty(db, reason=DebtReason.absent) -> Debt:
    """חובה חדשה לתלמידה ולמבחן שעוד אין להם חובה."""
    taken = {(d.student_id, d.event_id) for d in db.query(Debt).all()}
    for e in db.query(Event).filter(Event.status == EventStatus.published, Event.subject_id.isnot(None),
                                    Event.date < today()).order_by(Event.id):
        for p in e.participants:
            if (p.student_id, e.id) not in taken:
                d = mk.create_debt(db, db.get(Student, p.student_id), e, reason, _user(db, "sara"))
                assert d is not None
                db.flush()
                return d
    raise AssertionError("אין בנתוני הדמו מבחן עבר עם תלמידה בלי חובה")


def _session(db, days=20) -> MakeupSlot:
    s = MakeupSlot(date=today() + timedelta(days=days), time=time(14, 0))
    db.add(s)
    db.flush()
    return s


def _statuses(db, entity, eid):
    return [(h.old_value or {}).get("status") for h in db.query(History).filter_by(entity_type=entity, entity_id=eid)
            .order_by(History.id)], [(h.new_value or {}).get("status") for h in
                                     db.query(History).filter_by(entity_type=entity, entity_id=eid).order_by(History.id)]


# ---------- ישויות לפי §4.6 ----------

def test_tables_and_columns_follow_the_tech_spec(db):
    insp = inspect(db.get_bind())
    cols = {t: {c["name"] for c in insp.get_columns(t)} for t in
            ("makeup_duties", "makeup_requests", "makeup_sessions", "makeup_session_exams")}
    assert {"id", "student_id", "original_event_id", "reason", "subject_id", "teacher_name", "status",
            "close_reason", "closed_by"} <= cols["makeup_duties"]
    assert {"id", "duty_id", "attempt_no", "opened_by_user_id", "batch_id", "status", "eligibility_by",
            "eligibility_at", "eligibility_note", "session_id", "placement_approved_by", "placement_approved_at",
            "result", "no_show_reason", "voice_timing"} <= cols["makeup_requests"]
    assert {"id", "date", "start_time", "status", "change_reason"} <= cols["makeup_sessions"]
    assert {"session_id", "original_event_id"} <= cols["makeup_session_exams"]
    assert "debts" not in insp.get_table_names() and "makeup_slots" not in insp.get_table_names()


def test_status_values_are_those_of_the_spec():
    assert {m.value for m in DebtReason} == {"absent", "failed", "postponement_approved"}
    assert {m.value for m in DebtStatus} == {"open", "in_progress", "closed_passed", "closed_manual", "cancelled"}
    # §4.6 + "ממתינה לאישור חריגה" מתרשים UML §10.5
    assert {m.value for m in MRStatus} == {
        "awaiting_eligibility", "eligibility_rejected", "awaiting_session_choice", "awaiting_exception",
        "awaiting_placement", "placed", "passed", "failed", "no_show", "cancelled", "expired",
        "approved_unpaid"}  # expired: M4; approved_unpaid: תשלום במזכירות (החלטה 1690)
    assert {m.value for m in SlotStatus} == {"published", "changed", "cancelled", "held", "completed"}
    from app.models import CallPref
    assert {m.value for m in CallPref} == {"2_days", "1_day", "morning", "none"}


@pytest.mark.parametrize("table,bad", [
    ("makeup_duties", "status = 'closed'"), ("makeup_duties", "reason = 'postponed'"),
    ("makeup_requests", "status = 'eligible'"), ("makeup_sessions", "status = 'done'"),
])
def test_database_rejects_unknown_values(tx, table, bad):
    rid = tx.execute(text(f"SELECT id FROM {table} LIMIT 1")).scalar()
    with pytest.raises(IntegrityError):
        tx.execute(text(f"UPDATE {table} SET {bad} WHERE id = :id"), {"id": rid})


# ---------- טבלאות המעברים ----------

@pytest.mark.parametrize("fn,allowed,enum_cls", [
    (can_transition_duty, DUTY_ALLOWED, DebtStatus),
    (can_transition_request, REQUEST_ALLOWED, MRStatus),
    (can_transition_session, SESSION_ALLOWED, SlotStatus),
])
def test_transition_tables_match_the_state_machines(fn, allowed, enum_cls):
    for old in [None, *enum_cls]:
        for new in enum_cls:
            expected = new in allowed[old] or new == old
            assert fn(old, new) is expected, f"{old} -> {new}"


def test_every_allowed_transition_can_be_assigned():
    for cls, allowed in ((Debt, DUTY_ALLOWED), (MakeupRequest, REQUEST_ALLOWED), (MakeupSlot, SESSION_ALLOWED)):
        for old, targets in allowed.items():
            for new in targets:
                obj = _at(cls, old)
                obj.status = new
                assert obj.status == new


@pytest.mark.parametrize("cls,old,new", [
    (Debt, D.closed_passed, D.open),  # נסגרה – עברה: רק בתיקון תוצאה חוזרת ל"בתהליך" (M5)
    (Debt, D.cancelled, D.open),  # בוטלה – סופי
    (Debt, D.open, D.closed_passed),  # "עברה" רק מתוך "בתהליך"
    (MakeupRequest, R.awaiting_eligibility, R.passed),  # תוצאה רק למשובצת
    (MakeupRequest, R.awaiting_session_choice, R.awaiting_placement),  # אין אישור שיבוץ של המזכירות (M4)
    (MakeupRequest, R.awaiting_session_choice, R.awaiting_exception),  # אין חריגה (M4)
    (MakeupRequest, R.expired, R.awaiting_eligibility),  # פגה ← בקשה חדשה
    (MakeupRequest, R.failed, R.awaiting_session_choice),  # לא עברה ← ניסיון חדש, לא אותה בקשה
    (MakeupRequest, R.eligibility_rejected, R.awaiting_session_choice),
    (MakeupRequest, R.no_show, R.placed),
    (MakeupSlot, S.cancelled, S.published),
    (MakeupSlot, S.completed, S.held),
    (MakeupSlot, S.held, S.changed),
])
def test_illegal_transition_raises(cls, old, new):
    obj = _at(cls, old)
    with pytest.raises(InvalidMakeupTransition) as err:
        obj.status = new
    assert (err.value.old, err.value.new) == (old, new)


@pytest.mark.parametrize("cls,first", [
    (Debt, D.in_progress), (MakeupRequest, R.passed), (MakeupRequest, R.expired), (MakeupSlot, S.held),
])
def test_entity_cannot_be_born_in_a_late_status(cls, first):
    with pytest.raises(InvalidMakeupTransition):
        cls(status=first)


# ---------- פונקציה אחת לכל ישות: בודקת ורושמת היסטוריה ----------

def test_duty_transition_is_recorded_in_history(tx):
    d = _fresh_duty(tx)
    sec = _user(tx, "sara")
    mk.set_debt_status(tx, d, D.closed_manual, sec, "פטור")
    tx.flush()
    h = tx.query(History).filter_by(entity_type="debt", entity_id=d.id).order_by(History.id.desc()).first()
    assert (h.old_value, h.new_value, h.reason, h.actor_id) == ({"status": "open"}, {"status": "closed_manual"},
                                                                 "פטור", sec.id)
    assert d.close_reason == "פטור" and d.closed_by_id == sec.id


def test_service_refuses_illegal_transition_without_writing(tx):
    d = _fresh_duty(tx)
    mk.set_debt_status(tx, d, D.cancelled, None, "תיקון")
    tx.flush()
    n = tx.query(History).filter_by(entity_type="debt", entity_id=d.id).count()
    with pytest.raises(InvalidMakeupTransition):
        mk.set_debt_status(tx, d, D.open, None)
    assert d.status == D.cancelled
    assert tx.query(History).filter_by(entity_type="debt", entity_id=d.id).count() == n


def test_request_and_session_transitions_are_recorded(tx):
    d = _fresh_duty(tx)
    sec, coord = _user(tx, "sara"), mk.subject_coordinator(tx, d)
    mr = mk.open_requests(tx, [d], sec)[0]
    mk.decide_eligibility(tx, [mr], coord, True, None)
    s = _session(tx)
    mk.set_session_status(tx, s, S.cancelled, sec, "אין מורה")
    tx.flush()
    old, new = _statuses(tx, "makeup_request", mr.id)
    assert ("awaiting_eligibility", "awaiting_session_choice") in zip(old, new)
    assert mr.eligibility_by_id == coord.id and mr.eligibility_at is not None
    assert _statuses(tx, "slot", s.id)[1][-1] == "cancelled"


# ---------- כללים עסקיים ----------

def test_absent_duty_starts_open_without_request(tx):
    d = _fresh_duty(tx, DebtReason.absent)
    assert d.status == D.open and d.requests == []


def test_failed_duty_starts_with_an_automatic_request(tx):
    """M4 (הצעה §4): "לא עברה" משובצת אוטומטית ליום הבא בתור, ואם אין – בקשה ב"לבחור מועד" (החלטה 318)."""
    d = _fresh_duty(tx, DebtReason.failed)
    assert d.status == D.in_progress and [r.status for r in d.requests] in ([R.placed], [R.awaiting_session_choice])


def test_postponement_duty_starts_with_request_choosing_a_session(tx):
    """BR-13, §5.6: דחייה מאושרת – בקשה ישר ב-awaiting_session_choice, בלי אישור זכאות."""
    d = _fresh_duty(tx, DebtReason.postponement_approved)
    assert d.status == D.in_progress
    assert [r.status for r in d.requests] == [R.awaiting_session_choice]


def test_only_one_non_cancelled_duty_per_student_and_exam(tx):
    """§4.6: ייחודי (student, original_event) לחובה לא מבוטלת – גם במסד."""
    d = _fresh_duty(tx)
    tx.add(Debt(student_id=d.student_id, event_id=d.event_id, reason=DebtReason.absent))
    with pytest.raises(IntegrityError):
        tx.flush()


def test_cancelled_duty_does_not_block_a_new_one(tx):
    d = _fresh_duty(tx)
    mk.cancel_debt(tx, d, None, "תיקון סטטוס")
    again = mk.create_debt(tx, d.student, d.event, DebtReason.failed, None)
    tx.flush()
    assert again is not None and again.id != d.id


def test_create_duty_is_idempotent_even_after_manual_close(tx):
    d = _fresh_duty(tx)
    mk.close_manually(tx, d, _user(tx, "sara"), "עבודה חלופית")
    assert mk.create_debt(tx, d.student, d.event, DebtReason.absent, None) is None


def test_opening_a_request_moves_duty_to_in_progress(tx):
    d = _fresh_duty(tx)
    mr = mk.open_requests(tx, [d], _user(tx, "sara"))[0]
    assert (mr.status, mr.attempt_no, d.status) == (R.awaiting_eligibility, 1, D.in_progress)


def test_eligibility_rejected_returns_duty_to_open(tx):
    d = _fresh_duty(tx)
    mr = mk.open_requests(tx, [d], _user(tx, "sara"))[0]
    mk.decide_eligibility(tx, [mr], mk.subject_coordinator(tx, d), False, "לא הגישה עבודה")
    assert (mr.status, d.status) == (R.eligibility_rejected, D.open)


def _placed(tx, d=None):
    d = d or _fresh_duty(tx)
    sec = _user(tx, "sara")
    mr = mk.open_requests(tx, [d], sec)[0]
    mk.decide_eligibility(tx, [mr], mk.subject_coordinator(tx, d), True, None)
    s = _session(tx)
    s.events = [d.event]
    tx.flush()
    placement.pick(tx, mr, s, sec)  # M4: אחרי אישור המרכזת – שיבוץ בלי אישור מזכירה
    assert mr.status == R.placed and mr.slot_id == s.id
    return d, mr, sec


def test_passed_closes_the_duty(tx):
    d, mr, sec = _placed(tx)
    mk.set_result(tx, mr, "passed", sec)
    assert (mr.status, mr.result, d.status) == (R.passed, "passed", D.closed_passed)


def test_failed_closes_request_and_reopens_duty_for_new_eligibility(tx):
    """BR-17, §5.6: לא עברה – הבקשה נסגרת, החובה חוזרת ל-open, וניסיון חדש מתחיל בזכאות."""
    d, mr, sec = _placed(tx)
    mk.set_result(tx, mr, "failed", sec)
    assert (mr.status, d.status) == (R.failed, D.open)
    nxt = mk.open_requests(tx, [d], sec)[0]
    assert (nxt.status, nxt.attempt_no) == (R.awaiting_eligibility, 2)


def test_no_show_keeps_eligibility_and_returns_to_session_choice(tx):
    """BR-17, §5.6: לא הגיעה – אותה בקשה חוזרת ל-awaiting_session_choice, והסיבה נשמרת."""
    d, mr, sec = _placed(tx)
    n_requests, missed = len(d.requests), mr.slot_id
    mk.set_result(tx, mr, "no_show", sec, reason="מחלה")
    tx.flush()
    assert (mr.status, mr.result, mr.no_show_reason) == (R.awaiting_session_choice, "no_show", "מחלה")
    assert mr.slot_id == missed and mk.shown_status(mr) == R.no_show  # מופיעה בתוצאות המועד שהחמיצה
    assert d.status == D.in_progress and len(d.requests) == n_requests
    old, new = _statuses(tx, "makeup_request", mr.id)
    assert list(zip(old, new))[-2:] == [("placed", "no_show"), ("no_show", "awaiting_session_choice")]


def test_third_makeup_on_a_day_is_blocked(tx):
    """הצעה §6.3: עד שתי השלמות ביום. יום עם שתיים לא ניתן לבחירה, ואין בקשת חריגה (M4, החלטה 313)."""
    sec = _user(tx, "sara")
    day = _session(tx, days=25)
    first = _fresh_duty(tx)
    student = first.student
    duties = [first]
    for e in tx.query(Event).filter(Event.status == EventStatus.published, Event.subject_id.isnot(None),
                                    Event.id != first.event_id).order_by(Event.id):
        if len(duties) == 3:
            break
        if not tx.query(Debt).filter_by(student_id=student.id, event_id=e.id).first():
            duties.append(mk.create_debt(tx, student, e, DebtReason.absent, sec))
    day.events = [d.event for d in duties]
    tx.flush()
    for d in duties[:2]:
        placement.request_makeup(tx, d, day, "מחלה", None, sec)
    with pytest.raises(Exception) as err:
        placement.request_makeup(tx, duties[2], day, "מחלה", None, sec)
    assert "מבחני השלמה" in str(err.value.detail)
    assert tx.query(ExceptionRequest).count() == tx.query(ExceptionRequest).filter(
        ExceptionRequest.status != "pending").count()


def test_cancelling_a_duty_cancels_the_active_request(tx):
    """BR-15: תיקון סטטוס במבחן המקורי מבטל את החובה ואת הבקשה הפעילה."""
    d, mr, _ = _placed(tx)
    mk.cancel_debt(tx, d, None, "תיקון סטטוס")
    assert (d.status, mr.status) == (D.cancelled, R.cancelled)


def test_manual_close_cancels_the_active_request(tx):
    d = _fresh_duty(tx)
    mr = mk.open_requests(tx, [d], _user(tx, "sara"))[0]
    mk.close_manually(tx, d, _user(tx, "sara"), "פטור")
    assert (d.status, mr.status) == (D.closed_manual, R.cancelled)


def test_cancelled_session_releases_placements(tx):
    d, mr, sec = _placed(tx)
    from app.services import makeup_sessions as ms
    ms.cancel_session(tx, mr.slot, "אין מורה", sec)
    assert (mr.status, mr.slot_id) == (R.awaiting_session_choice, None)


def test_past_session_with_placements_is_held_and_empty_one_completed(tx):
    from app.services import lifecycle
    d, mr, sec = _placed(tx)
    busy, empty = mr.slot, _session(tx)
    busy.date = empty.date = today() - timedelta(days=1)
    tx.flush()
    lifecycle.mark_past_sessions(tx)
    assert (busy.status, empty.status) == (S.held, S.completed)


def test_all_results_complete_the_session(tx):
    d, mr, sec = _placed(tx)
    s = mr.slot
    mk.set_session_status(tx, s, S.held, None)
    mk.set_result(tx, mr, "passed", sec)
    assert s.status == S.completed


def test_held_session_completes_when_last_examinee_cancelled(tx):
    """FIX63: מועד "התקיים – ממתין לתוצאות" שהנבחנת האחרונה בו בוטלה (סגירה ידנית של החובה) עובר ל"הושלם" מיד,
    כי אין לו תוצאה להזין (החלטות 175, 1330)."""
    from app.services import lifecycle
    d, mr, sec = _placed(tx)
    slot = mr.slot
    slot.date = today() - timedelta(days=1)
    tx.flush()
    lifecycle.mark_past_sessions(tx)
    assert slot.status == S.held
    mk.close_manually(tx, d, mk.subject_coordinator(tx, d), "פטור", "exemption")
    assert slot.status == S.completed
    assert _statuses(tx, "slot", slot.id)[1][-1] == "completed"


def test_daily_run_completes_held_session_left_without_examinees(tx):
    """FIX63: רשת ביטחון – מועד שכבר נתקע ב"התקיים" בלי נבחנות משובצות נסגר בריצה היומית (החלטה 1331)."""
    from app.services import lifecycle
    d, mr, sec = _placed(tx)
    slot = mr.slot
    slot.date = today() - timedelta(days=1)
    mk.set_session_status(tx, slot, S.held, None)
    mr.status = R.cancelled  # מצב ישן שנוצר לפני התיקון, בלי לעבור ב-set_mr_status
    tx.flush()
    lifecycle.mark_past_sessions(tx)
    assert slot.status == S.completed


def test_held_session_with_other_examinee_stays_held_after_cancel(tx):
    """FIX63: כשנשארה במועד נבחנת משובצת נוספת – הוא נשאר "ממתין לתוצאות"."""
    d, mr, sec = _placed(tx)
    slot = mr.slot
    _, other, _ = _placed(tx)
    other.slot_id = slot.id  # נבחנת נוספת באותו מועד
    mk.set_session_status(tx, slot, S.held, None)
    tx.flush()
    mk.close_manually(tx, d, mk.subject_coordinator(tx, d), "פטור", "exemption")
    assert slot.status == S.held


# ---------- API: מעבר לא חוקי = 409, והרשאות ----------

def test_illegal_transition_through_the_api_is_409(client, as_, db):
    d = _fresh_duty(db)
    mk.cancel_debt(db, d, None, "תיקון")
    db.commit()
    coord = mk.subject_coordinator(db, d)
    r = client.post(f"/api/debts/{d.id}/close", headers=as_(coord.username), json={"reason": "פטור"})
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["code"] == "invalid_status_transition"
    assert body["details"] == {"entity": "makeup_duty", "from": "cancelled", "to": "closed_manual"}
    db.expire_all()
    assert db.get(Debt, d.id).status == D.cancelled


def test_history_permissions_per_role(client, as_, db):
    """היסטוריית חובה, בקשה ומועד: מי רואה (200) ומי לא (403). טכנולוגי §15.3."""
    mr = db.query(MakeupRequest).order_by(MakeupRequest.id).first()
    d = mr.debt
    coord = mk.subject_coordinator(db, d)
    other = next(u for u in ("miriam", "chana", "dvora") if u != coord.username)
    s = db.query(MakeupSlot).first()
    expect = {
        ("debt", d.id): {"sara": 200, "rivka": 200, coord.username: 200, other: 403, "leah": 200, "talmida": 403},
        ("makeup_request", mr.id): {"sara": 200, coord.username: 200, other: 403, "leah": 200, "talmida": 403},
        ("slot", s.id): {"sara": 200, coord.username: 200, other: 200, "leah": 200, "talmida": 403},
    }
    for (etype, eid), by_user in expect.items():
        for username, status in by_user.items():
            r = client.get(f"/api/history/{etype}/{eid}", headers=as_(username))
            assert r.status_code == status, (etype, username, r.status_code)
    assert client.get(f"/api/history/debt/{d.id}").status_code == 401


# ---------- מיגרציה קדימה ואחורה ----------

def test_migration_round_trip_keeps_rows_and_values(db):
    from alembic import command
    from alembic.config import Config

    from app.db import engine

    cfg = Config(os.path.join(ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(ROOT, "alembic"))
    db.close()

    def snapshot(c, duties, reqs, req_status, reason):
        return (dict(c.execute(text(f"SELECT status, count(*) FROM {duties} GROUP BY status")).all()),
                dict(c.execute(text(f"SELECT {req_status}, count(*) FROM {reqs} GROUP BY {req_status}")).all()),
                dict(c.execute(text(f"SELECT {reason}, count(*) FROM {duties} GROUP BY {reason}")).all()))

    with engine.connect() as c:
        before = snapshot(c, "makeup_duties", "makeup_requests", "status", "reason")
    assert before[1].get("placed") and before[1].get("awaiting_eligibility")
    try:
        command.downgrade(cfg, "d8f2a018c3e5")  # המיגרציה שלפני 022
        with engine.connect() as c:
            down = snapshot(c, "debts", "makeup_requests", "status", "reason")
            assert down[1].get("assigned") == before[1]["placed"]
            assert sum(down[0].values()) == sum(before[0].values())
    finally:
        command.upgrade(cfg, "head")
    with engine.connect() as c:
        assert snapshot(c, "makeup_duties", "makeup_requests", "status", "reason") == before

