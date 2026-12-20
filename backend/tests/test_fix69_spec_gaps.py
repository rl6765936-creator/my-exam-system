"""FIX69 (#354): התאמה לאפיון בשינוי מועד.

1. הזזה רגילה (מבחן אחד) ליום של מבחן קודש: התלמידות המשותפות עוברות להשלמה של מבחן הקודש, כמו בשרשרת
   (הצעת האפיון 18.12 §3 "מבחני קודש", החלטה 834). מרכזת הקודש מאשרת כמו כל מרכזת שנפגעת.
2. הדחיפות של בקשת אישור נקבעת לפי התאריך המוקדם מבין כל התאריכים שבבקשה: התאריך הנוכחי והחדש, ובשרשרת כל
   ה"מ-" וה"אל" (הצעת 18.12 §3 "דחיפות", החלטה 504). גם ב-`approvals.tick`.
3. יום שישי (ההגדרה `events.exam_exceptional_weekdays`) לא מוצע ברשימת החלופות, וההזזה האוטומטית בגלל חג לא
   מזיזה אליו (תשובת המרכזות ח3, החלטה 1060).
"""
from datetime import date, datetime, time, timedelta

import pytest

from app import clock
from app.models import ApprovalRequest, Chain, Debt, DebtReason, Event, EventType, History, RequestStatus, Student
from app.services import approvals, auto_sync, chain
from app.services import clash as engine
from app.services.groups import participant_ids
from app.services.school_calendar import SchoolDays
from tests.test_chain import _days, _event, _kodesh, _user, no_availability  # noqa: F401

REASON = "הזזה לצורך בדיקה"


def _preview(client, as_, e, d, who="miriam"):
    r = client.post(f"/api/events/{e.id}/change-date/preview", headers=as_(who), json={"date": d.isoformat()})
    assert r.status_code == 200, r.text
    return r.json()


def _change(client, as_, e, d, who="miriam", **kw):
    body = {"date": d.isoformat(), "reason": REASON, **kw}
    r = client.post(f"/api/events/{e.id}/change-date", headers=as_(who), json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _vote(client, as_, rid, who):
    r = client.post(f"/api/approvals/{rid}/vote", headers=as_(who), json={"decision": "approved"})
    assert r.status_code == 200, r.text
    return r.json()


# ======================= פער 1: הזזה רגילה ליום של מבחן קודש =======================

def test_regular_move_onto_kodesh_day_sends_shared_students_to_makeup(client, as_, db, no_availability):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    k = _kodesh(db, d[3])  # אותה שעה: התנגשות של ממש (same_day)
    shared = participant_ids(a) & participant_ids(k)
    assert shared
    pv = _preview(client, as_, a, d[3])
    assert pv["has_clash"] and pv["chains"] == []
    assert [m["event_id"] for m in pv["kodesh_makeups"]] == [k.id]
    assert pv["kodesh_makeups"][0]["students"] == len(shared) and not pv["kodesh_makeups"][0]["can_return"]
    out = _change(client, as_, a, d[3], send_request=True)
    assert out["status"] == "pending"
    rid = out["request_id"]
    db.expire_all()
    req = db.get(ApprovalRequest, rid)
    assert k.owner_id in {v.approver_id for v in req.decisions}
    assert db.query(Debt).filter(Debt.event_id == k.id).count() == 0, "לפני האישור שום דבר לא זז"
    # דף הבקשה מראה למאשרת שהתלמידות עוברות להשלמה
    view = client.get(f"/api/approvals/{rid}", headers=as_("pessi")).json()
    assert [m["event_id"] for m in view["kodesh_makeups"]] == [k.id]
    assert _vote(client, as_, rid, "pessi")["status"] == "approved"
    db.expire_all()
    assert db.get(Event, a.id).date == d[3]
    assert db.get(Event, k.id).date == d[3], "מבחן הקודש לא זז"
    debts = db.query(Debt).filter(Debt.event_id == k.id).all()
    assert {x.student_id for x in debts} == shared
    assert all(x.reason == DebtReason.postponement_approved for x in debts)
    st = db.get(Student, debts[0].student_id)
    assert not chain.can_return(db, st.id, db.get(Event, k.id)), "השעות חופפות: אי אפשר לחזור"


def test_regular_move_when_hours_allow_both_needs_kodesh_approval_and_student_may_return(
        client, as_, db, no_availability):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1], time=time(10, 0), duration_minutes=60)
    k = _kodesh(db, d[3], time=time(8, 0), duration_minutes=60)  # same_day_ok: רק אזהרת עומס
    pv = _preview(client, as_, a, d[3])
    assert not pv["has_clash"]
    assert pv["needs_request"] and k.owner.full_name in pv["needs_approval_from"]
    assert pv["kodesh_makeups"][0]["can_return"]
    # בלי send_request לא נשמר: צריך את אישור מרכזת הקודש
    assert _change(client, as_, a, d[3])["saved"] is False
    db.expire_all()
    assert db.get(Event, a.id).date == d[1]
    rid = _change(client, as_, a, d[3], send_request=True)["request_id"]
    _vote(client, as_, rid, "pessi")
    db.expire_all()
    debt = db.query(Debt).filter(Debt.event_id == k.id).first()
    assert debt is not None
    st = db.get(Student, debt.student_id)
    assert chain.can_return(db, st.id, db.get(Event, k.id))
    chain.return_to_kodesh_day(db, st, db.get(Event, k.id), _user(db, "pessi"))
    db.commit()


def test_external_exam_moved_onto_kodesh_day_moves_now_with_makeups(client, as_, db, no_availability):
    """מבחן חיצוני שהגוף החיצוני הזיז: אין בקשת אישור, ולכן ההשלמות נפתחות מיד."""
    d = _days(db, 8)
    a = _event(db, "miriam", d[1], type=EventType.external_exam, fixed=True, postponable=False,
               allow_advance=False, time=time(10, 0), duration_minutes=60)
    k = _kodesh(db, d[3], time=time(8, 0), duration_minutes=60)
    out = _change(client, as_, a, d[3])
    assert out["saved"] and out["status"] == "published", out
    db.expire_all()
    debts = db.query(Debt).filter(Debt.event_id == k.id).all()
    assert {x.student_id for x in debts} == participant_ids(a) & participant_ids(k)
    st = db.get(Student, debts[0].student_id)
    assert chain.can_return(db, st.id, db.get(Event, k.id))
    assert db.query(History).filter(History.entity_type == "event", History.entity_id == k.id,
                                    History.action.contains("עברו להשלמה")).count() == 1


def test_kodesh_appearing_while_waiting_cancels_the_request(client, as_, db, no_availability):
    """F5: מבחן קודש חדש ביום היעד, שלא היה בבקשה – הבקשה מתבטלת כי המצב השתנה."""
    d = _days(db, 8)
    a = _event(db, "miriam", d[1], time=time(10, 0), duration_minutes=60)
    _event(db, "chana", d[3], time=time(10, 0), duration_minutes=60)
    rid = _change(client, as_, a, d[3], send_request=True)["request_id"]
    _kodesh(db, d[3], time=time(13, 0), duration_minutes=60)  # same_day_ok: לא "התנגשות חדשה" במנוע
    _vote(client, as_, rid, "chana")
    db.expire_all()
    assert db.get(ApprovalRequest, rid).status != RequestStatus.approved
    assert db.get(Event, a.id).date == d[1]


def test_move_without_kodesh_is_unchanged(client, as_, db, no_availability):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    pv = _preview(client, as_, a, d[3])
    assert pv["kodesh_makeups"] == [] and not pv["needs_request"]
    assert _change(client, as_, a, d[3])["status"] == "published"
    assert db.query(Chain).join(ApprovalRequest, isouter=True).filter(ApprovalRequest.event_id == a.id).count() == 0


# ======================= פער 2: דחיפות לפי התאריך המוקדם =======================

def _at(day: date) -> datetime:
    return datetime.combine(day, time(9, 0))


def test_postponing_tomorrows_exam_far_away_is_urgent(client, as_, db, no_availability):
    d = _days(db, 40)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[30])  # התנגשות ביום היעד: נשלחת בקשה
    with clock.frozen(_at(d[0])):  # המבחן מחר
        rid = _change(client, as_, a, d[30], send_request=True)["request_id"]
    db.expire_all()
    req = db.get(ApprovalRequest, rid)
    assert req.urgent, "המבחן מחר: הבקשה דחופה גם כשהתאריך החדש רחוק"


def test_tick_escalates_by_the_current_date_too(client, as_, db, no_availability):
    d = _days(db, 40)
    a = _event(db, "miriam", d[10])
    _event(db, "chana", d[30])
    with clock.frozen(_at(d[0])):
        rid = _change(client, as_, a, d[30], send_request=True)["request_id"]
    db.expire_all()
    req = db.get(ApprovalRequest, rid)
    assert not req.urgent
    req.due_at = _at(d[20])  # כאילו היעד רחוק
    db.commit()
    with clock.frozen(_at(d[9])):  # המבחן מחר, היעד עוד רחוק
        approvals.tick(db)
        db.commit()
    db.expire_all()
    assert db.get(ApprovalRequest, rid).urgent


def test_chain_urgency_by_the_earliest_step(client, as_, db, no_availability):
    d = _days(db, 40)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[30])
    with clock.frozen(_at(d[0])):
        r = client.post(f"/api/events/{a.id}/chain/preview", headers=as_("miriam"), json={"date": d[30].isoformat()})
        chains = r.json()["chains"]
        assert chains, r.json()
        r = client.post(f"/api/events/{a.id}/chain", headers=as_("miriam"),
                        json={"steps": chains[0]["steps"], "reason": REASON})
        assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ApprovalRequest, r.json()["request_id"]).urgent


# ======================= יום שישי בחלופות ובהזזה האוטומטית =======================

def _thursday_before_school_friday(db, start: date) -> date:
    sd = SchoolDays(db)
    d = start
    while not (d.weekday() == 3 and sd.is_school_day(d) and sd.is_school_day(d + timedelta(days=1))):
        d += timedelta(days=1)
    return d


@pytest.mark.exceptional_day
def test_alternatives_do_not_offer_friday(db):
    thu = _thursday_before_school_friday(db, _days(db, 1)[0])
    a = _event(db, "miriam", thu)
    alts = engine.alternatives(db, target=thu, student_ids=participant_ids(a), event_type=EventType.internal_exam,
                               exclude_event_ids={a.id}, count=20)
    days = [date.fromisoformat(x["date"]) for x in alts]
    assert days and all(x.weekday() != 4 for x in days), days


@pytest.mark.exceptional_day
def test_alternatives_for_other_event_types_still_offer_friday(db):
    thu = _thursday_before_school_friday(db, _days(db, 1)[0])
    a = _event(db, "miriam", thu)
    alts = engine.alternatives(db, target=thu, student_ids=participant_ids(a), event_type=EventType.trip,
                               exclude_event_ids={a.id}, count=20)
    assert any(date.fromisoformat(x["date"]).weekday() == 4 for x in alts)


@pytest.mark.exceptional_day
def test_auto_move_for_holiday_skips_friday(db):
    thu = _thursday_before_school_friday(db, _days(db, 1)[0])
    a = _event(db, "miriam", thu)
    nxt = auto_sync.next_free_day(db, a)
    assert nxt is not None and nxt.weekday() != 4 and nxt > thu + timedelta(days=1), nxt
