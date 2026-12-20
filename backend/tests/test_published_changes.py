"""שינויים במבחן שפורסם (Issue #163, C1): שינוי תאריך, ביטול ושינוי רשימת נבחנות.

עסקי §6.1.1, §6.1.3, §5.1.4 · טכנולוגי §4.4, §10.1, §15.3 · UML §10.1, BR-04..BR-06, F7 ·
הצעת האפיון 18.12 §3, §6 · החלטות 760–779.

כל בדיקה יוצרת אירועים בתאריכים רחוקים ונפרדים (`_day()`), כדי שלא יתנגשו בנתוני הדמו או זו בזו.
חנה (מחשבים) מתנגשת עם מרים (חינוך מיוחד), אסתר (הוראת אנגלית) ודבורה (גננות): יש תלמידות משותפות.
"""
from datetime import date, time, timedelta
from itertools import count

import pytest

from app import clock
from app.clock import today
from app.models import (
    ApprovalRequest, Availability, Debt, DebtReason, DebtStatus, Event, EventStatus, EventType,
    GroupType, History, MakeupRequest, MakeupSlot, MRStatus, Notification, PostponeRequest, PostponeStatus,
    RequestStatus, Specialization, Student, Subject, User,
)
from app.services import app_settings
from app.services import makeup as mk
from app.services import makeup_sessions as ms
from app.services import notify as notify_mod
from app.services.groups import build_participants, participant_ids
from app.services.school_calendar import SchoolDays

_counter = count()


def _day(db) -> date:
    sd = SchoolDays(db)
    return sd.add(today(), 600 + 3 * next(_counter))


SPEC_OF = {"miriam": ("דידקטיקה בחינוך המיוחד", "חינוך מיוחד"), "chana": ("מבני נתונים", "מחשבים"),
           "esther": ("דקדוק אנגלי", "הוראת אנגלית"), "dvora": ("התפתחות הילד", "גננות")}


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _event(db, who, d, *, type=EventType.internal_exam, status=EventStatus.published, **kw) -> Event:
    """אירוע ישירות במסד (בלי הטופס), עם כל הקבוצה כמשתתפות."""
    subject_name, spec_name = SPEC_OF[who]
    subj = db.query(Subject).filter_by(name=subject_name).one()
    spec = db.query(Specialization).filter_by(name=spec_name).one()
    fields = dict(type=type, title=f"C1 {subject_name} {d.isoformat()} #{next(_counter)}", subject_id=subj.id,
                  group_type=GroupType.specialization, group_id=spec.id, date=d, time=time(9, 0),
                  blocked_before=0, blocked_after=0, fixed=False, postponable=True, allow_advance=True,
                  owner_id=_user(db, who).id, status=status)
    fields.update(kw)
    e = Event(**fields)
    db.add(e)
    db.flush()
    build_participants(db, e)
    db.commit()
    return e


@pytest.fixture()
def no_availability(db):
    db.query(Availability).delete()
    db.commit()
    yield
    db.query(Availability).delete()
    db.commit()


@pytest.fixture()
def calls(monkeypatch):
    """הצינתוקים שנשלחו (student_id, טקסט), בלי ספק אמיתי."""
    sent: list[tuple[int | None, str]] = []

    def fake(db, phone, text, ref=None, student_id=None):
        sent.append((student_id, text))
        return "ok"
    monkeypatch.setattr(notify_mod, "place_call", fake)
    return sent


def _notes(db, kind, **flt):
    return db.query(Notification).filter(Notification.kind == kind).filter_by(**flt).all()


def _change(client, as_, who, eid, d, reason="סיבה", **kw):
    return client.post(f"/api/events/{eid}/change-date", headers=as_(who),
                       json={"date": d.isoformat(), "reason": reason, **kw})


# ======================= [082] שינוי תאריך בלי התנגשות =======================

def test_date_change_without_clash_saves_at_once_and_moves_blocked_days(client, as_, db, no_availability):
    e = _event(db, "chana", _day(db), blocked_before=1, blocked_after=1)
    other = _event(db, "miriam", _day(db))
    target = _day(db)
    r = _change(client, as_, "chana", e.id, target)
    assert r.status_code == 200 and r.json()["status"] == "published", r.text
    db.expire_all()
    assert db.get(Event, e.id).date == target and db.get(Event, e.id).moved
    h = db.query(History).filter_by(entity_type="event", entity_id=e.id, action="שינוי תאריך").one()
    assert h.reason == "סיבה" and h.new_value == {"date": target.isoformat()}
    # הימים החסומים מחושבים מהתאריך: אירוע של מרים ביום החסום החדש מתנגש
    sd = SchoolDays(db)
    r = client.post(f"/api/events/{e.id}/change-date/preview", headers=as_("chana"),
                    json={"date": sd.add(other.date, 1).isoformat()})
    assert r.status_code == 200 and r.json()["has_clash"], r.text


def test_reason_is_required(client, as_, db):
    e = _event(db, "chana", _day(db))
    r = _change(client, as_, "chana", e.id, _day(db), reason="  ")
    assert r.status_code == 400, r.text


def test_students_get_one_merged_message_for_several_changes(client, as_, db, no_availability):
    e = _event(db, "chana", _day(db))
    sid = next(iter(participant_ids(e)))
    for _ in range(2):
        assert _change(client, as_, "chana", e.id, _day(db)).status_code == 200
    db.expire_all()
    rows = db.query(Notification).filter_by(student_id=sid, group_key=f"event-change-{e.id}").all()
    assert len(rows) == 1 and len(rows[0].body.splitlines()) == 2


def test_adjacent_coordinators_get_a_digest_notice(client, as_, db, no_availability):
    target = _day(db)
    e = _event(db, "chana", _day(db))
    _event(db, "miriam", SchoolDays(db).add(target, 1))
    assert _change(client, as_, "chana", e.id, target).status_code == 200
    db.expire_all()
    assert _notes(db, "adjacent_change", user_id=_user(db, "miriam").id, ref_id=e.id)


@pytest.mark.parametrize("fields, move, text", [
    (dict(postponable=False), +1, "לא ניתן לדחייה"),
    (dict(max_postpone_days=1), +4, "מעבר למקסימום ימי הדחייה"),
    (dict(allow_advance=False), -1, "לא מותר להקדים"),
    (dict(max_advance_days=1), -4, "מעבר למקסימום ימי ההקדמה"),
])
def test_postpone_and_advance_rules_are_enforced_on_the_server(client, as_, db, fields, move, text):
    e = _event(db, "chana", _day(db), **fields)
    target = SchoolDays(db).add(e.date, move)
    r = _change(client, as_, "chana", e.id, target)
    assert r.status_code == 400 and text in r.text, r.text
    r = client.post(f"/api/events/{e.id}/change-date/preview", headers=as_("chana"),
                    json={"date": target.isoformat()})
    assert text in (r.json().get("rule_error") or ""), r.text


# ---------- הצעת האפיון 18.12 §6: הקדמה ----------

def test_advance_sends_in_app_and_a_call(client, as_, db, calls, no_availability):
    e = _event(db, "chana", _day(db))
    ids = participant_ids(e)
    r = _change(client, as_, "chana", e.id, SchoolDays(db).add(e.date, -2))
    assert r.status_code == 200, r.text
    assert {sid for sid, _ in calls} == ids
    db.expire_all()
    assert all(_notes(db, "event_moved", student_id=sid, ref_id=e.id) for sid in ids)


def test_postponement_sends_no_call(client, as_, db, calls, no_availability):
    e = _event(db, "chana", _day(db))
    assert _change(client, as_, "chana", e.id, SchoolDays(db).add(e.date, 2)).status_code == 200
    assert calls == []


@pytest.fixture()
def setting(db):
    """משנה הגדרה למשך הבדיקה ומחזיר אותה בסוף."""
    changed: dict[str, object] = {}
    root = _user(db, "rivka")

    def _set(key, value):
        changed.setdefault(key, app_settings.get(key, db))
        app_settings.set_value(db, key, value, root)
        db.commit()
    yield _set
    for k, v in changed.items():
        app_settings.set_value(db, k, v, root)
    db.commit()


def test_call_on_advance_can_be_turned_off(client, as_, db, calls, setting, no_availability):
    setting("changes.call_on_advance", False)
    e = _event(db, "chana", _day(db))
    assert _change(client, as_, "chana", e.id, SchoolDays(db).add(e.date, -2)).status_code == 200
    assert calls == []


# ---------- מבחן חיצוני שהגוף החיצוני מזיז ----------

def _external(db, who, d):
    return _event(db, who, d, type=EventType.external_exam, fixed=True, postponable=False, allow_advance=False)


def test_external_exam_moves_even_though_it_is_fixed_and_without_an_approval_request(client, as_, db, no_availability):
    d, target = _day(db), _day(db)
    ext = _external(db, "chana", d)
    _event(db, "miriam", target)  # באותו יום מבחן אחר לאותן תלמידות
    r = _change(client, as_, "chana", ext.id, target, reason="הגוף החיצוני העביר")
    assert r.status_code == 200 and r.json()["status"] == "published", r.text
    db.expire_all()
    assert db.get(Event, ext.id).date == target
    assert not db.query(ApprovalRequest).filter_by(event_id=ext.id).count()


def test_external_move_alerts_the_coordinator_of_the_clashing_exam(client, as_, db, no_availability):
    d, target = _day(db), _day(db)
    ext = _external(db, "chana", d)
    other = _event(db, "miriam", target)
    assert _change(client, as_, "chana", ext.id, target).status_code == 200
    db.expire_all()
    [n] = _notes(db, "external_moved_clash", user_id=_user(db, "miriam").id, ref_id=other.id)
    assert n.needs_action and other.title in n.body and ext.title in n.body
    # והמבחן האחר לא זז לבד
    assert db.get(Event, other.id).date == target


def test_external_move_without_a_clash_alerts_nobody(client, as_, db, no_availability):
    ext = _external(db, "chana", _day(db))
    _event(db, "miriam", _day(db))
    assert _change(client, as_, "chana", ext.id, _day(db)).status_code == 200
    db.expire_all()
    assert not [n for n in _notes(db, "external_moved_clash") if ext.title in (n.body or "")]


# ======================= [083] התנגשות: בקשת אישור =======================

def test_clash_creates_a_date_request_and_the_old_date_stays(client, as_, db, calls, no_availability):
    d, target = _day(db), _day(db)
    e = _event(db, "chana", d)
    _event(db, "miriam", target)
    r = _change(client, as_, "chana", e.id, target)
    assert r.status_code == 200 and r.json()["saved"] is False and r.json()["has_clash"], r.text
    r = _change(client, as_, "chana", e.id, target, send_request=True)
    assert r.json()["status"] == "pending", r.text
    db.expire_all()
    req = db.get(ApprovalRequest, r.json()["request_id"])
    assert req.kind.value == "date" and req.old_value == {"date": d.isoformat()} \
        and req.new_value == {"date": target.isoformat()}
    ev = db.get(Event, e.id)
    assert ev.date == d and ev.status == EventStatus.published and not ev.moved
    # התלמידות לא רואות שינוי
    sid = next(iter(participant_ids(ev)))
    assert not _notes(db, "event_moved", student_id=sid, ref_id=e.id) and calls == []


def test_approval_runs_the_same_logic_as_a_direct_change(client, as_, db, calls, no_availability):
    target = _day(db)
    e = _event(db, "chana", SchoolDays(db).add(target, 5))
    _event(db, "miriam", target)
    req_id = _change(client, as_, "chana", e.id, target, send_request=True, reason="הקדמה").json()["request_id"]
    r = client.post(f"/api/approvals/{req_id}/vote", headers=as_("miriam"), json={"decision": "approved"})
    assert r.status_code == 200, r.text
    db.expire_all()
    ev = db.get(Event, e.id)
    assert ev.date == target and ev.moved
    h = db.query(History).filter_by(entity_type="event", entity_id=e.id, action="שינוי תאריך").one()
    assert h.approver_id == _user(db, "miriam").id and h.reason == "הקדמה"
    assert {sid for sid, _ in calls} == participant_ids(ev)  # הקדמה גם בדרך האישור: הודעה וגם צינתוק


def test_rejected_request_leaves_the_event_where_it_was(client, as_, db, no_availability):
    d, target = _day(db), _day(db)
    e = _event(db, "chana", d)
    _event(db, "miriam", target)
    req_id = _change(client, as_, "chana", e.id, target, send_request=True).json()["request_id"]
    assert client.post(f"/api/approvals/{req_id}/vote", headers=as_("miriam"),
                       json={"decision": "rejected", "note": "לא מתאים"}).status_code == 200
    db.expire_all()
    assert db.get(Event, e.id).date == d
    assert db.get(ApprovalRequest, req_id).status == RequestStatus.rejected


# ---------- מבחן שזז: בקשות השלמה ודחייה של תלמידות ----------

def test_pending_postpone_request_is_cancelled_when_the_exam_moves(client, as_, db, no_availability):
    e = _event(db, "chana", _day(db))
    sid = next(iter(participant_ids(e)))
    pr = PostponeRequest(student_id=sid, event_id=e.id, reason="מחלה")
    db.add(pr)
    db.commit()
    assert _change(client, as_, "chana", e.id, _day(db)).status_code == 200
    db.expire_all()
    assert db.get(PostponeRequest, pr.id).status == PostponeStatus.cancelled
    assert _notes(db, "postpone_cancelled", student_id=sid, ref_id=e.id)


def test_approved_postponement_duty_is_cancelled_when_the_exam_moves(client, as_, db, no_availability):
    e = _event(db, "chana", _day(db))
    st = db.get(Student, next(iter(participant_ids(e))))
    duty = mk.create_debt(db, st, e, DebtReason.postponement_approved, _user(db, "sara"))
    db.commit()
    assert _change(client, as_, "chana", e.id, _day(db)).status_code == 200
    db.expire_all()
    duty = db.get(Debt, duty.id)
    assert duty.status == DebtStatus.cancelled
    assert all(r.status == MRStatus.cancelled for r in duty.requests)
    assert _notes(db, "debt_cancelled", student_id=st.id)


def test_duties_of_other_reasons_stay_when_the_exam_moves(client, as_, db, no_availability):
    e = _event(db, "chana", _day(db))
    st = db.get(Student, next(iter(participant_ids(e))))
    duty = mk.create_debt(db, st, e, DebtReason.absent, _user(db, "sara"))
    db.commit()
    assert _change(client, as_, "chana", e.id, _day(db)).status_code == 200
    db.expire_all()
    assert db.get(Debt, duty.id).status == DebtStatus.open


@pytest.fixture()
def clean_slots(db):
    """מועדי השלמה פתוחים מבדיקות אחרות לא משתתפים בבדיקה: הם מסומנים כמבוטלים לפני שהבדיקה יוצרת את שלה."""
    db.query(MakeupSlot).filter(MakeupSlot.status.in_(["published", "changed"])).update(
        {"status": "cancelled"}, synchronize_session=False)
    db.commit()


def _placed_makeup(db, student: Student, slot: MakeupSlot) -> MakeupRequest:
    """השלמה של תלמידה במבחן עבר חדש, משובצת למועד slot ומאושרת."""
    past = _event(db, "chana", clock.today() - timedelta(days=20 + next(_counter)))
    duty = mk.create_debt(db, student, past, DebtReason.absent, _user(db, "sara"))
    [mr] = mk.open_requests(db, [duty], _user(db, "sara"))
    mk.decide_eligibility(db, [mr], mk.subject_coordinator(db, duty), True, None)
    mk.pick_slot(db, mr, slot, _user(db, "sara"))
    mk.approve_assignment(db, mr, _user(db, "sara"))
    db.commit()
    return mr


def _slot(db, d):
    subject = db.query(Subject).filter_by(name=SPEC_OF["chana"][0]).one()
    s = ms.create_session(db, d, time(14, 0), [subject.id], [], _user(db, "sara"))
    db.commit()
    return s


def test_exam_moved_onto_her_makeup_day_moves_her_to_another_makeup_day_with_a_call(client, as_, db, calls,
                                                                                    no_availability, clean_slots):
    d, target, later = _day(db), _day(db), _day(db)
    e = _event(db, "chana", d)
    st = db.get(Student, next(iter(participant_ids(e))))
    slot_a, slot_b = _slot(db, target), _slot(db, later)
    mr = _placed_makeup(db, st, slot_a)
    assert _change(client, as_, "chana", e.id, target).status_code == 200
    db.expire_all()
    mr = db.get(MakeupRequest, mr.id)
    assert mr.slot_id == slot_b.id and mr.status == MRStatus.placed
    assert any(sid == st.id for sid, _ in calls)
    assert _notes(db, "makeup_auto_moved", student_id=st.id)


def test_without_another_makeup_day_she_goes_back_to_choosing(client, as_, db, calls, no_availability, clean_slots):
    d, target = _day(db), _day(db)
    e = _event(db, "chana", d)
    st = db.get(Student, next(iter(participant_ids(e))))
    mr = _placed_makeup(db, st, _slot(db, target))
    assert _change(client, as_, "chana", e.id, target).status_code == 200
    db.expire_all()
    mr = db.get(MakeupRequest, mr.id)
    assert mr.status == MRStatus.awaiting_session_choice and mr.slot_id is None
    assert any(sid == st.id for sid, _ in calls)


def test_she_can_still_pick_the_makeup_day_of_the_exam_herself(client, as_, db, calls, no_availability, clean_slots):
    d, target = _day(db), _day(db)
    e = _event(db, "chana", d)
    st = db.get(Student, next(iter(participant_ids(e))))
    slot = _slot(db, target)
    mr = _placed_makeup(db, st, slot)
    _change(client, as_, "chana", e.id, target)
    db.expire_all()
    mr = db.get(MakeupRequest, mr.id)
    mk.pick_slot(db, mr, db.get(MakeupSlot, slot.id), _user(db, "sara"))
    assert mr.status == MRStatus.awaiting_placement


def test_auto_move_can_be_turned_off(client, as_, db, calls, setting, no_availability, clean_slots):
    setting("changes.auto_move_makeup", False)
    d, target, later = _day(db), _day(db), _day(db)
    e = _event(db, "chana", d)
    st = db.get(Student, next(iter(participant_ids(e))))
    slot_a = _slot(db, target)
    _slot(db, later)
    mr = _placed_makeup(db, st, slot_a)
    _change(client, as_, "chana", e.id, target)
    db.expire_all()
    assert db.get(MakeupRequest, mr.id).slot_id == slot_a.id


# ======================= [084] ביטול מבחן =======================

def _cancel(client, as_, who, eid, reason="בוטל בהחלטת ההנהלה"):
    return client.post(f"/api/events/{eid}/cancel", headers=as_(who), json={"reason": reason})


def test_cancel_requires_a_reason(client, as_, db):
    e = _event(db, "chana", _day(db))
    assert _cancel(client, as_, "chana", e.id, reason=" ").status_code == 400
    db.expire_all()
    assert db.get(Event, e.id).status == EventStatus.published


def test_cancel_preview_shows_the_impact(client, as_, db, no_availability):
    d = _day(db)
    e = _event(db, "chana", d)
    _event(db, "miriam", SchoolDays(db).add(d, 1))
    st = db.get(Student, next(iter(participant_ids(e))))
    mk.create_debt(db, st, e, DebtReason.postponement_approved, _user(db, "sara"))
    db.add(PostponeRequest(student_id=next(iter(participant_ids(e) - {st.id})), event_id=e.id, reason="מחלה"))
    db.commit()
    out = client.get(f"/api/events/{e.id}/cancel/preview", headers=as_("chana")).json()
    assert out["students"] == len(participant_ids(e))
    assert out["adjacent"] and out["approved_postponement_duties"] == 1 and out["postpone_requests"] == 1


def test_cancel_sets_status_and_the_engine_no_longer_counts_the_exam(client, as_, db, no_availability):
    d = _day(db)
    e = _event(db, "chana", d)
    assert _cancel(client, as_, "chana", e.id).status_code == 200
    db.expire_all()
    assert db.get(Event, e.id).status == EventStatus.cancelled
    h = db.query(History).filter_by(entity_type="event", entity_id=e.id, action="ביטול").one()
    assert h.reason == "בוטל בהחלטת ההנהלה"
    # אותו יום פנוי: מרים קובעת מבחן לאותן תלמידות, בלי התנגשות
    other = _event(db, "miriam", d)
    r = client.post(f"/api/events/{other.id}/change-date/preview", headers=as_("miriam"),
                    json={"date": SchoolDays(db).add(d, 3).isoformat()})
    assert r.status_code == 200
    from app.services import events as svc
    assert not [f for f in svc.check_event(db, other) if f.event_id == e.id]


def test_cancel_frees_the_blocked_days(client, as_, db, no_availability):
    d = _day(db)
    e = _event(db, "chana", d, blocked_after=2)
    inside = SchoolDays(db).add(d, 1)
    other = _event(db, "miriam", SchoolDays(db).add(d, 6))
    from app.services import events as svc
    assert [f for f in svc.check_event(db, other, on_date=inside) if f.event_id == e.id]
    assert _cancel(client, as_, "chana", e.id).status_code == 200
    db.expire_all()
    assert not [f for f in svc.check_event(db, db.get(Event, other.id), on_date=inside) if f.event_id == e.id]


def test_cancel_notifies_students_and_adjacent_coordinators(client, as_, db, no_availability):
    d = _day(db)
    e = _event(db, "chana", d)
    _event(db, "miriam", SchoolDays(db).add(d, 1))
    assert _cancel(client, as_, "chana", e.id).status_code == 200
    db.expire_all()
    sid = next(iter(participant_ids(e)))
    assert _notes(db, "event_cancelled", student_id=sid, ref_id=e.id)
    assert _notes(db, "adjacent_change", user_id=_user(db, "miriam").id, ref_id=e.id)


def test_cancel_cancels_approved_postponement_duties_and_tells_the_student(client, as_, db, no_availability):
    e = _event(db, "chana", _day(db))
    st = db.get(Student, next(iter(participant_ids(e))))
    duty = mk.create_debt(db, st, e, DebtReason.postponement_approved, _user(db, "sara"))
    db.commit()
    assert _cancel(client, as_, "chana", e.id).status_code == 200
    db.expire_all()
    duty = db.get(Debt, duty.id)
    assert duty.status == DebtStatus.cancelled and "בוטל" in (duty.close_reason or "")
    assert all(r.status == MRStatus.cancelled for r in duty.requests)
    assert _notes(db, "debt_cancelled", student_id=st.id)


def test_cancel_keeps_the_duties_when_the_setting_is_off(client, as_, db, setting, no_availability):
    setting("changes.cancel_approved_postponement_duties", False)
    e = _event(db, "chana", _day(db))
    st = db.get(Student, next(iter(participant_ids(e))))
    duty = mk.create_debt(db, st, e, DebtReason.postponement_approved, _user(db, "sara"))
    db.commit()
    assert _cancel(client, as_, "chana", e.id).status_code == 200
    db.expire_all()
    assert db.get(Debt, duty.id).status != DebtStatus.cancelled


def test_cancel_clears_pending_list_reminders(client, as_, db, no_availability):
    from app.models import ListStatus
    e = _event(db, "chana", _day(db), list_status=ListStatus.pending, list_pending_since=today())
    assert _cancel(client, as_, "chana", e.id).status_code == 200
    db.expire_all()
    e = db.get(Event, e.id)
    assert e.list_status == ListStatus.none and e.list_pending_since is None


def test_cancelled_exam_cannot_be_changed_again(client, as_, db, no_availability):
    e = _event(db, "chana", _day(db))
    assert _cancel(client, as_, "chana", e.id).status_code == 200
    assert _cancel(client, as_, "chana", e.id).status_code == 400
    assert _change(client, as_, "chana", e.id, _day(db)).status_code == 400


def test_cancel_closes_a_pending_approval_request_of_the_event(client, as_, db, no_availability):
    d, target = _day(db), _day(db)
    e = _event(db, "chana", d)
    _event(db, "miriam", target)
    req_id = _change(client, as_, "chana", e.id, target, send_request=True).json()["request_id"]
    # בקשה פתוחה נועלת: קודם מבטלים אותה
    assert client.post(f"/api/approvals/{req_id}/cancel", headers=as_("chana")).status_code == 200
    assert _cancel(client, as_, "chana", e.id).status_code == 200
    db.expire_all()
    assert db.get(ApprovalRequest, req_id).status == RequestStatus.cancelled


def test_date_preview_counts_requests_and_makeups_that_will_change(client, as_, db, clean_slots, no_availability):
    d, target = _day(db), _day(db)
    e = _event(db, "chana", d)
    st = db.get(Student, next(iter(participant_ids(e))))
    mk.create_debt(db, st, e, DebtReason.postponement_approved, _user(db, "sara"))
    _placed_makeup(db, db.get(Student, next(iter(participant_ids(e) - {st.id}))), _slot(db, target))
    r = client.post(f"/api/events/{e.id}/change-date/preview", headers=as_("chana"), json={"date": target.isoformat()})
    out = r.json()
    assert out["approved_postponement_duties"] == 1 and out["makeups_on_new_day"] == 1, out
