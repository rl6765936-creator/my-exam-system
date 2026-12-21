"""בחירת יום השלמה ושיבוץ (משימה M4, #153; הצעת האפיון 18.12 §4, §5, §6.3; החלטות 310–321).

בקשה בשלב אחד (יום וסיבה), אישור מרכזת ("מאושר" / "לא מאושר" / "תגשי אליי"), "חובה להגיע אליה",
עד שתי השלמות ביום, פקיעה ביום ההשלמה, שיבוץ אוטומטי של מי שלא עברה, החלפת יום וביטול.
"""
import itertools
from datetime import datetime, time, timedelta

import pytest
from fastapi import HTTPException

from app.clock import frozen, today
from app.models import (
    Availability, CoordinatorPreference, Debt, DebtReason, DebtStatus, Event, EventParticipant, EventStatus,
    EventType, GroupType, History, MakeupRequest, MakeupSlot, MRStatus, Notification, SlotChangeRequest, Student,
    Subject, User,
)
from app.services import home, jobs
from app.services import makeup as mk
from app.services import makeup_placement as pl
from app.services import makeup_sessions as ms
from app.services.coordinator_prefs import APPROVAL_IN_PERSON
from app.services.util import with_check_digit

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)

_n = itertools.count(1)
_days = itertools.count(200)  # כל בדיקה בימים רחוקים משלה, כדי שספירת "שתיים ביום" לא תתערבב


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _subject_of(db, username) -> Subject:
    return db.query(Subject).filter_by(coordinator_id=_user(db, username).id).order_by(Subject.id).first()


def _student(db, username: str | None = None) -> Student:
    if username:
        return _user(db, username).student
    i = next(_n)
    st = Student(first_name="בדיקה", last_name=f"M4-{i}", national_id=with_check_digit(f"77{i:06d}"))
    db.add(st)
    db.flush()
    return st


def _fresh_subject(db, coord: str = COORD) -> Subject:
    """מקצוע חדש בלי ימי השלמה קיימים, לבדיקות של "היום הבא בתור"."""
    s = Subject(name=f"מקצוע M4 {next(_n)}", coordinator_id=_user(db, coord).id)
    db.add(s)
    db.flush()
    return s


def _duty(db, st: Student, coord: str = COORD, reason=DebtReason.absent, subject: Subject | None = None) -> Debt:
    owner = _user(db, coord)
    e = Event(type=EventType.internal_exam, title=f"מבחן M4 #{next(_n)}", subject_id=(subject or _subject_of(db, coord)).id,
              group_type=GroupType.institution, group_id=None, date=today() - timedelta(days=5), time=time(9),
              owner_id=owner.id, typed_by_id=owner.id, status=EventStatus.published)
    db.add(e)
    db.flush()
    db.add(EventParticipant(event_id=e.id, student_id=st.id))
    db.flush()
    d = mk.create_debt(db, st, e, reason, _user(db, SEC))
    assert d is not None
    return d


def _slot(db, coord: str = COORD, days: int | None = None, subject: Subject | None = None) -> MakeupSlot:
    d = today() + timedelta(days=days if days is not None else next(_days))
    return ms.create_session(db, d, time(14, 30), [(subject or _subject_of(db, coord)).id], [], _user(db, SEC))


def _notes(db, to: Student | User, kind: str) -> list[Notification]:
    q = db.query(Notification).filter(Notification.kind == kind)
    if isinstance(to, Student):
        q = q.filter(Notification.student_id == to.id)
    else:
        q = q.filter(Notification.user_id == to.id)
    return q.all()


def _pending(db, st=None, coord=COORD, slot=None, reason="מחלה", text=None) -> MakeupRequest:
    st = st or _student(db)
    d = _duty(db, st, coord)
    slot = slot or _slot(db, coord)
    return pl.request_makeup(db, d, slot, reason, text, _user(db, STUDENT) if st.id == _user(db, STUDENT).student_id
                             else _user(db, SEC))


# ---------------- בקשה בשלב אחד ----------------

def test_request_with_day_and_reason_waits_for_coordinator(db):
    mr = _pending(db)
    assert mr.status == MRStatus.awaiting_eligibility
    assert mr.slot_id is not None and mr.request_reason == "מחלה"
    assert mr.debt.status == DebtStatus.in_progress
    assert _notes(db, _user(db, COORD), "makeup_request_new")
    db.rollback()


def test_free_text_reason_and_other_needs_text(db):
    st = _student(db)
    d = _duty(db, st)
    s = _slot(db)
    with pytest.raises(Exception) as ei:
        pl.request_makeup(db, d, s, "אחר", "  ", _user(db, SEC))
    assert "סיבה" in str(ei.value.detail)
    with pytest.raises(Exception):
        pl.request_makeup(db, d, s, "לא ברשימה", None, _user(db, SEC))
    with pytest.raises(Exception):
        pl.request_makeup(db, d, s, None, None, _user(db, SEC))
    mr = pl.request_makeup(db, d, s, None, "חתונה של אחותי", _user(db, SEC))
    assert mr.request_reason == "חתונה של אחותי"
    db.rollback()


def test_only_days_that_include_the_exam_and_not_past(db):
    st = _student(db)
    d = _duty(db, st, COORD)
    other = _slot(db, KODESH)
    assert other.id not in {o["id"] for o in pl.slot_options(db, d)}
    with pytest.raises(Exception):
        pl.request_makeup(db, d, other, "מחלה", None, _user(db, SEC))
    past = MakeupSlot(date=today(), time=time(8), subjects=[_subject_of(db, COORD)])
    db.add(past)
    db.flush()
    with pytest.raises(Exception):
        pl.request_makeup(db, d, past, "מחלה", None, _user(db, SEC))
    db.rollback()


def test_pending_is_not_in_the_day_list_and_is_grey_for_the_student(db):
    from app.routers.makeup_sessions import session_out
    from app.services import student_calendar as cal
    from app.services.makeup_requests import duty_card
    mr = _pending(db)
    slot = mr.slot
    assert mr.id not in {x["request_id"] for x in session_out(db, slot, None, full=True)["examinees"]}
    card = duty_card(db, mr.debt)
    assert card["next_action"] == "pending" and card["slot"]["pending"] is True
    item = next(i for i in cal.board_items(db, mr.debt.student, slot.date, slot.date) if i["kind"] == "makeup_mine")
    assert item["pending"] is True
    db.rollback()


def test_two_per_day_third_day_is_full(db):
    st = _student(db)
    day = next(_days)
    s1 = _slot(db, days=day)
    s2 = _slot(db, days=day)
    pl.request_makeup(db, _duty(db, st), s1, "מחלה", None, _user(db, SEC))
    pl.request_makeup(db, _duty(db, st), s2, "מחלה", None, _user(db, SEC))
    third = _duty(db, st)
    assert all(o["full"] for o in pl.slot_options(db, third) if o["id"] in (s1.id, s2.id))
    with pytest.raises(Exception) as ei:
        pl.request_makeup(db, third, s1, "מחלה", None, _user(db, SEC))
    assert "2 מבחני השלמה" in str(ei.value.detail)
    db.rollback()


# ---------------- אישור המרכזת ----------------

def test_approve_places_and_notifies(db):
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    assert mr.status == MRStatus.placed and mr.placement_approved_by_id == _user(db, COORD).id
    assert mr in mk.slot_examinees(db, mr.slot)
    assert any("אושרה" in n.title for n in _notes(db, mr.debt.student, "assigned"))
    db.rollback()


def test_reject_reopens_duty_and_hides_the_note_from_the_student(db):
    from app.services.makeup_requests import duty_card
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), False, "לא מוצדק")
    assert mr.status == MRStatus.eligibility_rejected and mr.debt.status == DebtStatus.open
    assert not mr.note_visible_to_student
    assert all("לא מוצדק" not in (n.body or "") for n in _notes(db, mr.debt.student, "eligibility"))
    assert duty_card(db, mr.debt).get("rejection_note") is None
    db.rollback()


def test_coordinator_can_choose_to_show_the_rejection_note(db):
    """FIX54 (#318): ההערה חובה ולא מוצגת לתלמידה, אלא אם המרכזת בחרה שהתלמידה תראה אותה."""
    from app.services.makeup_requests import duty_card
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), False, "חסר אישור רפואי", show_note=True)
    assert mr.note_visible_to_student
    assert any("חסר אישור רפואי" in (n.body or "") for n in _notes(db, mr.debt.student, "eligibility"))
    assert duty_card(db, mr.debt)["rejection_note"] == "חסר אישור רפואי"
    h = db.query(History).filter_by(entity_type="makeup_request", entity_id=mr.id).all()
    assert any((x.new_value or {}).get("note_visible_to_student") for x in h)
    db.rollback()


def test_api_reject_with_visible_note(client, as_, db):
    mr = _pending(db)
    db.commit()
    r = client.post("/api/makeup-requests/eligibility", headers=as_(COORD),
                    json={"ids": [mr.id], "approve": False, "note": "חסר אישור", "show_note_to_student": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(MakeupRequest, mr.id).note_visible_to_student


def test_cannot_approve_on_the_makeup_day(db):
    mr = _pending(db)
    with frozen(datetime.combine(mr.slot.date, time(8))):
        with pytest.raises(Exception) as ei:
            pl.decide(db, [mr], _user(db, COORD), True, None)
    assert ei.value.status_code == 409
    db.rollback()


def test_see_me_keeps_pending_and_notifies(db):
    from app.services.makeup_requests import duty_card
    mr = _pending(db)
    pl.see_me(db, mr, _user(db, COORD))
    assert mr.status == MRStatus.awaiting_eligibility and mr.see_me_at is not None
    assert _notes(db, mr.debt.student, "makeup_see_me")
    assert duty_card(db, mr.debt)["status_label"] == "המרכזת מבקשת שתגשי אליה"
    with pytest.raises(Exception):
        pl.see_me(db, mr, _user(db, COORD))
    db.rollback()


def test_api_approve_see_me_scope(client, as_, db):
    mr = _pending(db)
    db.commit()
    assert client.post(f"/api/makeup-requests/{mr.id}/see-me", headers=as_(KODESH)).status_code == 403
    for who in (STUDENT, SEC, SUPER, MGMT):
        assert client.post(f"/api/makeup-requests/{mr.id}/see-me", headers=as_(who)).status_code == 403
    assert client.post(f"/api/makeup-requests/{mr.id}/see-me", headers=as_(COORD)).status_code == 200
    r = client.get("/api/makeup-requests/eligibility", headers=as_(COORD)).json()
    row = next(x for x in r if x["id"] == mr.id)
    assert row["see_me"] and row["request_reason"] == "מחלה" and row["slot"]["id"] == mr.slot_id
    r = client.post("/api/makeup-requests/eligibility", headers=as_(COORD), json={"ids": [mr.id], "approve": True})
    assert r.status_code == 200
    db.expire_all()
    assert db.get(MakeupRequest, mr.id).status == MRStatus.placed


def test_substitute_coordinator_sees_and_approves(db):
    miriam, bracha = _user(db, COORD), _user(db, KODESH)
    db.add(Availability(user_id=miriam.id, unavailable_until=today() + timedelta(days=3), substitute_id=bracha.id))
    db.flush()
    mr = _pending(db)
    assert bracha in pl.approvers(db, mr.debt)
    assert any(r["id"] == mr.id for it in home.p_eligibility(db, bracha, {bracha.id, miriam.id})
               for r in it["data"]["rows"])
    pl.decide(db, [mr], bracha, True, None)
    assert mr.status == MRStatus.placed
    db.rollback()


# ---------------- "חובה להגיע אליה" ----------------

def test_in_person_mode_goes_to_lookup_not_to_requests(db):
    miriam = _user(db, COORD)
    db.add(CoordinatorPreference(user_id=miriam.id, key="makeups.approval_mode", value=APPROVAL_IN_PERSON))
    db.flush()
    mr = _pending(db)
    ids = {miriam.id}
    assert not any(r["id"] == mr.id for it in home.p_eligibility(db, miriam, ids) for r in it["data"]["rows"])
    [item] = home.p_eligibility_in_person(db, miriam, ids)
    assert item["link"] == "/coordinator/makeup-lookup" and any(r["id"] == mr.id for r in item["data"]["rows"])
    st, rows = pl.requests_for_national_id(db, miriam, mr.debt.student.national_id)
    assert st.id == mr.debt.student_id and [r.id for r in rows] == [mr.id]
    # מרכזת אחרת לא רואה את הבקשה
    assert pl.requests_for_national_id(db, _user(db, KODESH), mr.debt.student.national_id)[1] == []
    from app.services.makeup_requests import duty_card
    assert duty_card(db, mr.debt)["in_person"] is True
    db.rollback()


def test_lookup_endpoint(client, as_, db):
    mr = _pending(db)
    db.commit()
    nid = mr.debt.student.national_id
    r = client.get(f"/api/makeup-requests/by-student?national_id={nid}", headers=as_(COORD)).json()
    assert r["student"]["id"] == mr.debt.student_id and [x["id"] for x in r["requests"]] == [mr.id]
    assert client.get(f"/api/makeup-requests/by-student?national_id={nid}", headers=as_(KODESH)).json()["requests"] == []
    assert client.get("/api/makeup-requests/by-student?national_id=1", headers=as_(COORD)).json()["student"] is None
    for who in (STUDENT, SEC, SUPER, MGMT):
        assert client.get(f"/api/makeup-requests/by-student?national_id={nid}", headers=as_(who)).status_code == 403


# ---------------- פקיעה יום לפני ההשלמה (FIX54: היה ביום ההשלמה) ----------------

def _day_before(db, d):
    from app.services.school_calendar import SchoolDays
    return SchoolDays(db).add(d, -1)


def test_not_approved_by_the_day_before_expires(db, monkeypatch):
    mr = _pending(db)
    db.commit()
    before = _day_before(db, mr.slot.date)
    with frozen(datetime.combine(_day_before(db, before), time(8))):
        pl.expire_pending(db)
    assert mr.status == MRStatus.awaiting_eligibility  # יומיים לפני: עדיין ממתינה
    db.commit()
    monkeypatch.setattr(jobs, "_registry", {k: v for k, v in jobs._registry.items() if k == "makeups.expire_requests"})
    run = jobs.run_job("makeups.expire_requests", at=datetime.combine(before, time(7)))
    assert run.status == "ok", run.error
    db.expire_all()
    mr = db.get(MakeupRequest, mr.id)
    assert mr.status == MRStatus.expired and mr.debt.status == DebtStatus.open
    assert _notes(db, mr.debt.student, "makeup_expired")
    with frozen(datetime.combine(mr.slot.date, time(8))):
        assert pl.expire_pending(db)["expired"] == 0  # אידמפוטנטית
    db.rollback()


def test_cannot_approve_on_the_day_before(db):
    mr = _pending(db)
    with frozen(datetime.combine(_day_before(db, mr.slot.date), time(8))):
        with pytest.raises(HTTPException) as ei:
            pl.decide(db, [mr], _user(db, COORD), True, None)
    assert ei.value.status_code == 409
    with frozen(datetime.combine(_day_before(db, _day_before(db, mr.slot.date)), time(8))):
        pl.decide(db, [mr], _user(db, COORD), True, None)
    assert mr.status == MRStatus.placed
    db.rollback()


def test_expiry_days_before_is_a_setting(db):
    from app.services import app_settings
    assert app_settings.get("makeups.expire_school_days_before", db) == 1
    mr = _pending(db)
    app_settings.set_value(db, "makeups.expire_school_days_before", 0, _user(db, SUPER))
    try:
        with frozen(datetime.combine(_day_before(db, mr.slot.date), time(8))):
            pl.expire_pending(db)
        assert mr.status == MRStatus.awaiting_eligibility  # 0 = ביום ההשלמה עצמו, כמו קודם
        with frozen(datetime.combine(mr.slot.date, time(8))):
            pl.expire_pending(db)
        assert mr.status == MRStatus.expired
    finally:
        app_settings.set_value(db, "makeups.expire_school_days_before", 1, _user(db, SUPER))
        db.commit()


# ---------------- שיבוץ אוטומטי של מי שלא עברה ----------------

def test_failed_is_auto_placed_to_the_next_day(db):
    st = _student(db)
    subj = _fresh_subject(db)
    later = _slot(db, subject=subj)
    sooner = _slot(db, days=later.date.toordinal() - today().toordinal() - 1, subject=subj)
    d = _duty(db, st, reason=DebtReason.failed, subject=subj)
    a = mk.active_request(d)
    assert a.status == MRStatus.placed and a.slot_id == sooner.id
    assert any("שובצת" in n.title for n in _notes(db, st, "assigned"))
    assert not _notes(db, st, "debt_new")  # הודעה אחת בלבד
    db.rollback()


def test_failed_without_a_day_is_placed_when_a_day_opens(db):
    st = _student(db)
    subj = Subject(name=f"מקצוע M4 {next(_n)}", coordinator_id=_user(db, COORD).id)
    db.add(subj)
    db.flush()
    owner = _user(db, COORD)
    e = Event(type=EventType.internal_exam, title="מבחן בלי יום", subject_id=subj.id, group_type=GroupType.institution,
              group_id=None, date=today() - timedelta(days=3), time=time(9), owner_id=owner.id, typed_by_id=owner.id,
              status=EventStatus.published)
    db.add(e)
    db.flush()
    d = mk.create_debt(db, st, e, DebtReason.failed, _user(db, SEC))
    a = mk.active_request(d)
    assert a.status == MRStatus.awaiting_session_choice and a.slot_id is None
    s = ms.create_session(db, today() + timedelta(days=next(_days)), time(14), [subj.id], [], _user(db, SEC))
    assert a.status == MRStatus.placed and a.slot_id == s.id
    db.rollback()


def test_auto_place_skips_a_full_day(db):
    st = _student(db)
    subj = _fresh_subject(db)
    day = next(_days)
    full = [_slot(db, days=day, subject=subj), _slot(db, days=day, subject=subj)]
    for s in full:
        pl.request_makeup(db, _duty(db, st, subject=subj), s, "מחלה", None, _user(db, SEC))
    nxt = _slot(db, days=day + 1, subject=subj)
    d = _duty(db, st, reason=DebtReason.failed, subject=subj)
    assert mk.active_request(d).slot_id == nxt.id
    db.rollback()


def test_failed_can_change_day_without_approval(db):
    st = _student(db)
    _slot(db)
    d = _duty(db, st, reason=DebtReason.failed)
    a = mk.active_request(d)
    other = _slot(db)
    assert pl.pick(db, a, other, _user(db, SEC)) == {"result": "placed"}
    assert a.slot_id == other.id and a.status == MRStatus.placed
    db.rollback()


# ---------------- החלפת יום וביטול ----------------

def test_pending_can_change_day_and_withdraw(db):
    mr = _pending(db)
    other = _slot(db)
    assert pl.pick(db, mr, other, _user(db, SEC))["result"] == "pending"
    assert mr.slot_id == other.id and mr.status == MRStatus.awaiting_eligibility
    assert pl.withdraw(db, mr, _user(db, SEC), None)["result"] == "cancelled"
    assert mr.status == MRStatus.cancelled and mr.debt.status == DebtStatus.open
    db.rollback()


def test_approved_change_needs_coordinator_and_old_place_kept_until_then(db):
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    old, new = mr.slot, _slot(db)
    assert pl.pick(db, mr, new, _user(db, SEC))["result"] == "change_requested"
    assert mr.slot_id == old.id
    cr = pl.pending_change(db, mr)
    assert cr.new_slot_id == new.id
    items = home.p_makeup_changes(db, _user(db, COORD), {_user(db, COORD).id})
    assert any(it["id"] == cr.id for it in items)
    with pytest.raises(Exception):
        pl.pick(db, mr, _slot(db), _user(db, SEC))  # כבר יש בקשה ממתינה
    pl.decide_change(db, cr, _user(db, COORD), True, None)
    assert mr.slot_id == new.id and mr.status == MRStatus.placed and cr.status == "approved"
    db.rollback()


def test_rejected_change_keeps_the_placement(db):
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    old = mr.slot_id
    pl.pick(db, mr, _slot(db), _user(db, SEC))
    pl.decide_change(db, pl.pending_change(db, mr), _user(db, COORD), False, None)
    assert mr.slot_id == old and mr.status == MRStatus.placed
    db.rollback()


def test_cancel_of_approved_placement_needs_reason_and_approval(db):
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    with pytest.raises(Exception):
        pl.withdraw(db, mr, _user(db, SEC), " ")
    assert pl.withdraw(db, mr, _user(db, SEC), "לא אוכל")["result"] == "change_requested"
    assert mr.status == MRStatus.placed
    pl.decide_change(db, pl.pending_change(db, mr), _user(db, COORD), True, None)
    assert mr.status == MRStatus.cancelled and mr.debt.status == DebtStatus.open
    db.rollback()


@pytest.mark.parametrize("days_after", [0, 1])
def test_no_day_change_on_or_after_the_placed_day(db, days_after):
    """FIX4 (#204): ביום ההשלמה או אחריו אי אפשר להחליף יום – אחרת התלמידה נעלמת מרשימת היום שעבר."""
    st, subj = _student(db), _fresh_subject(db)
    first = _slot(db, subject=subj)
    d = _duty(db, st, reason=DebtReason.failed, subject=subj)
    a = mk.active_request(d)
    assert a.slot_id == first.id and a.status == MRStatus.placed
    later = _slot(db, days=(first.date - today()).days + 30, subject=subj)  # יום חדש שעוד לא עבר
    with frozen(datetime.combine(first.date + timedelta(days=days_after), time(8))):
        with pytest.raises(HTTPException) as ei:
            pl.pick(db, a, later, _user(db, STUDENT))
    assert ei.value.status_code == 400
    assert "יום ההשלמה" in str(ei.value.detail)
    assert a.slot_id == first.id and a.status == MRStatus.placed
    db.rollback()


@pytest.mark.parametrize("kind", ["change", "cancel"])
def test_coordinator_cannot_approve_change_on_or_after_the_placed_day(db, kind):
    """FIX4 (#204): בקשת החלפה או ביטול שממתינה לא מאושרת ביום ההשלמה או אחריו. דחייה עדיין אפשרית."""
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    placed_day = mr.slot
    if kind == "change":
        far = (placed_day.date - today()).days + 30  # יום חדש רחוק, כדי שהוא עצמו עוד לא עבר
        pl.pick(db, mr, _slot(db, days=far), _user(db, SEC))
    else:
        pl.withdraw(db, mr, _user(db, SEC), "לא אוכל")
    cr = pl.pending_change(db, mr)
    with frozen(datetime.combine(placed_day.date + timedelta(days=1), time(8))):
        with pytest.raises(HTTPException) as ei:
            pl.decide_change(db, cr, _user(db, COORD), True, None)
        assert ei.value.status_code == 400 and "יום ההשלמה" in str(ei.value.detail)
        assert cr.status == "pending" and mr.slot_id == placed_day.id and mr.status == MRStatus.placed
        pl.decide_change(db, cr, _user(db, COORD), False, None)
    assert cr.status == "rejected" and mr.slot_id == placed_day.id
    db.rollback()


def test_change_request_expires_on_the_new_day(db):
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    new = _slot(db)
    pl.pick(db, mr, new, _user(db, SEC))
    cr = pl.pending_change(db, mr)
    with frozen(datetime.combine(new.date, time(7))):
        assert pl.expire_pending(db)["changes_expired"] >= 1
    assert cr.status == "expired" and mr.status == MRStatus.placed
    db.rollback()


# ---------------- בקשת שינוי אחרי תוצאה (FIX5, #205) ----------------

def test_result_closes_pending_cancel_request(db):
    """תרחיש א: ביקשה ביטול, ואחר כך נבחנה ועברה. הבקשה נסגרת ויוצאת מהבקשות הממתינות של המרכזת."""
    mr = _pending(db)
    coord = _user(db, COORD)
    pl.decide(db, [mr], coord, True, None)
    assert pl.withdraw(db, mr, _user(db, SEC), "לא אוכל")["result"] == "change_requested"
    cr = pl.pending_change(db, mr)
    mk.set_result(db, mr, "passed", _user(db, SEC))
    assert cr.status == "cancelled" and mr.status == MRStatus.passed
    assert not any(it["id"] == cr.id for it in home.p_makeup_changes(db, coord, {coord.id}))
    assert any("הוזנה תוצאה" in h.action for h in db.query(History).filter_by(entity_type="makeup_request",
                                                                               entity_id=mr.id))
    db.rollback()


def test_change_request_cannot_be_approved_after_no_show(db):
    """תרחיש ב: ביקשה החלפה, ואחר כך סומנה "לא הגיעה". הבקשה נסגרת, ואישור מאוחר נדחה ב-409."""
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    old = mr.slot_id
    pl.pick(db, mr, _slot(db), _user(db, SEC))
    cr = pl.pending_change(db, mr)
    mk.set_result(db, mr, "no_show", _user(db, SEC), reason="חולה")
    assert cr.status == "cancelled" and mr.status == MRStatus.awaiting_session_choice and mr.slot_id == old
    cr.status = "pending"  # גם אם נשארה בקשה פתוחה – אי אפשר לאשר שינוי לשיבוץ שכבר לא בתוקף
    with pytest.raises(HTTPException) as e:
        pl.decide_change(db, cr, _user(db, COORD), True, None)
    assert e.value.status_code == 409 and mr.slot_id == old
    db.rollback()


def test_cancel_request_expires_on_the_makeup_day(db):
    """בקשת ביטול שלא אושרה עד יום ההשלמה – פגה, כמו בקשת החלפה (החלטה 316)."""
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    pl.withdraw(db, mr, _user(db, SEC), "לא אוכל")
    cr = pl.pending_change(db, mr)
    with frozen(datetime.combine(mr.slot.date - timedelta(days=1), time(7))):
        pl.expire_pending(db)
    assert cr.status == "pending"
    with frozen(datetime.combine(mr.slot.date, time(7))):
        assert pl.expire_pending(db)["changes_expired"] >= 1
    assert cr.status == "expired" and mr.status == MRStatus.placed
    assert _notes(db, mr.debt.student, "slot_change")
    db.rollback()


# ---------------- יום השלמה שבוטל ----------------

def test_cancelled_day_keeps_pending_request_without_a_day(db):
    mr = _pending(db)
    ms.cancel_session(db, mr.slot, "המורה חולה", _user(db, SEC))
    assert mr.status == MRStatus.awaiting_eligibility and mr.slot_id is None
    pl.decide(db, [mr], _user(db, COORD), True, None)
    assert mr.status == MRStatus.awaiting_session_choice  # אושרה – בוחרת יום בלי אישור נוסף
    assert pl.pick(db, mr, _slot(db), _user(db, SEC))["result"] == "placed"
    db.rollback()


# ---------------- היסטוריה ----------------

def test_every_step_is_in_history(db):
    mr = _pending(db)
    pl.see_me(db, mr, _user(db, COORD))
    pl.decide(db, [mr], _user(db, COORD), True, None)
    actions = [h.action for h in db.query(History).filter_by(entity_type="makeup_request", entity_id=mr.id)]
    assert any("נפתחה" in a for a in actions) and any("תגיע אליה" in a for a in actions)
    assert any("שובצה" in a for a in actions)
    db.rollback()


# ---------------- נקודות הקצה של התלמידה ----------------

def _talmida_duty(db) -> Debt:
    st = _user(db, STUDENT).student
    d = _duty(db, st)
    db.commit()
    return d


def test_student_endpoints_flow(client, as_, db):
    d = _talmida_duty(db)
    s = _slot(db)
    db.commit()
    opts = client.get(f"/api/me/makeups/{d.id}/slots", headers=as_(STUDENT)).json()
    assert s.id in {o["id"] for o in opts}
    duties = client.get("/api/me/duties", headers=as_(STUDENT)).json()
    assert "מחלה" in duties["reasons"]
    r = client.post(f"/api/me/makeups/{d.id}/request", headers=as_(STUDENT),
                    json={"slot_id": s.id, "reason": "אחר", "reason_text": "סיבה אישית"})
    assert r.status_code == 200 and r.json()["status"] == "awaiting_eligibility"
    card = next(c for c in client.get("/api/me/duties", headers=as_(STUDENT)).json()["cards"] if c["id"] == d.id)
    assert card["slot"]["pending"] and card["request_reason"] == "סיבה אישית"
    other = _slot(db)
    db.commit()
    assert client.post(f"/api/me/makeups/{d.id}/pick", headers=as_(STUDENT), json={"slot_id": other.id}).json() == \
        {"result": "pending"}
    assert client.post(f"/api/me/makeups/{d.id}/withdraw", headers=as_(STUDENT), json={}).json() == \
        {"result": "cancelled"}


@pytest.mark.parametrize("who", [COORD, KODESH, SEC, SUPER, MGMT])
def test_student_endpoints_are_student_only(client, as_, db, who):
    d = _talmida_duty(db)
    for path, body in ((f"/api/me/makeups/{d.id}/request", {"slot_id": 1, "reason": "מחלה"}),
                       (f"/api/me/makeups/{d.id}/pick", {"slot_id": 1}),
                       (f"/api/me/makeups/{d.id}/withdraw", {})):
        assert client.post(path, headers=as_(who), json=body).status_code == 403
    assert client.get(f"/api/me/makeups/{d.id}/slots", headers=as_(who)).status_code == 403


@pytest.mark.parametrize("who,expected", [(STUDENT, 403), (SEC, 403), (SUPER, 403), (MGMT, 403), (KODESH, 403),
                                          (COORD, 200)])
def test_change_decide_roles(client, as_, db, who, expected):
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    pl.pick(db, mr, _slot(db), _user(db, SEC))
    cr = pl.pending_change(db, mr)
    db.commit()
    r = client.post(f"/api/makeup-requests/changes/{cr.id}/decide", headers=as_(who), json={"approve": False})
    assert r.status_code == expected
    if expected == 200:
        db.expire_all()
        assert db.get(SlotChangeRequest, cr.id).status == "rejected"


def test_urgency_counts_school_days_not_calendar_days(db):
    """FIX6 (#206): דחיפות בקשת השלמה נספרת בימי לימודים, באותו כלל כמו בקשת אישור ("יומיים או פחות")."""
    from app.services.school_calendar import SchoolDays
    sd = SchoolDays(db)
    sun = today() + timedelta(days=60)
    while not (sun.weekday() == 6 and all(sd.is_school_day(sun + timedelta(days=i)) for i in range(6))):
        sun += timedelta(days=1)
    mon, wed, fri = sun + timedelta(days=1), sun + timedelta(days=3), sun + timedelta(days=5)

    def urgent(on, slot_day):
        with frozen(datetime.combine(on, time(9))):
            return pl.is_urgent(db, MakeupSlot(date=slot_day, time=time(14)))

    # FIX54 (#318): דחופה כשנשארו פחות מיומיים (makeups.urgent_school_days = 2; עד עכשיו "יומיים או פחות")
    assert urgent(wed - timedelta(days=1), wed)  # שלישי לרביעי: יום לימודים אחד
    assert not urgent(mon, wed)  # שני לרביעי: בדיוק שני ימי לימודים – כבר לא דחוף
    assert urgent(fri, sun + timedelta(days=7))  # שישי לראשון: שבת לא נספרת, יום לימודים אחד
    assert not urgent(sun, wed)  # ראשון לרביעי: שלושה ימי לימודים
    assert not pl.is_urgent(db, None)


def test_makeup_urgency_is_its_own_setting(db):
    """FIX54: הסף של בקשת השלמה נפרד מסף בקשת אישור על התנגשות (approval.urgent_if_days_before לא השתנה)."""
    from app.services import app_settings
    from app.services.school_calendar import SchoolDays
    assert app_settings.get("makeups.urgent_school_days", db) == 2
    assert app_settings.get("approval.urgent_if_days_before", db) == 2
    slot_day = SchoolDays(db).add(today(), 2)
    assert not pl.is_urgent(db, MakeupSlot(date=slot_day, time=time(14)))
    app_settings.set_value(db, "makeups.urgent_school_days", 3, _user(db, SUPER))
    try:
        assert pl.is_urgent(db, MakeupSlot(date=slot_day, time=time(14)))
    finally:
        app_settings.set_value(db, "makeups.urgent_school_days", 2, _user(db, SUPER))
        db.commit()


# ---------------- תזכורת זכאות נסגרת בכל סיום של הבקשה (FIX21, #261, החלטה 970) ----------------

def _with_reminder(db, monkeypatch) -> tuple[MakeupRequest, User]:
    """בקשה ממתינה עם תזכורת זכאות פתוחה אצל המרכזת (makeups.eligibility_reminder_days=0)."""
    from app.services import app_settings
    from app.services import makeup_requests as mr_svc
    from app.services.school_calendar import SchoolDays
    mr = _pending(db)
    orig = app_settings.get
    monkeypatch.setattr(app_settings, "get",
                        lambda k, db=None: 0 if k == "makeups.eligibility_reminder_days" else orig(k, db))
    with frozen(datetime.combine(SchoolDays(db).next_school_day(today()), time(7))):
        mr_svc.run_eligibility_reminders(db)
    coord = _user(db, COORD)
    assert _open_reminders(db, coord, mr)
    return mr, coord


def _open_reminders(db, coord: User, mr: MakeupRequest) -> list[Notification]:
    from app.services import digest
    return [n for n in digest._digest_notifications(db, coord)
            if n.kind == "eligibility_reminder" and n.ref_type == "makeup_request" and n.ref_id == mr.id]


def test_withdraw_marks_eligibility_reminder_handled(db, monkeypatch):
    mr, coord = _with_reminder(db, monkeypatch)
    pl.withdraw(db, mr, _user(db, SEC), None)
    assert not _open_reminders(db, coord, mr)
    db.rollback()


def test_expire_marks_eligibility_reminder_handled(db, monkeypatch):
    mr, coord = _with_reminder(db, monkeypatch)
    with frozen(datetime.combine(mr.slot.date, time(7))):
        pl.expire_pending(db)
    assert mr.status == MRStatus.expired
    assert not _open_reminders(db, coord, mr)
    db.rollback()


@pytest.mark.parametrize("how", ["cancel", "close"])
def test_cancel_or_close_duty_marks_eligibility_reminder_handled(db, monkeypatch, how):
    mr, coord = _with_reminder(db, monkeypatch)
    if how == "cancel":
        mk.cancel_debt(db, mr.debt, _user(db, SEC), "בוטל")
    else:
        mk.close_manually(db, mr.debt, coord, "פטור")
    assert mr.status == MRStatus.cancelled
    assert not _open_reminders(db, coord, mr)
    db.rollback()


# ---------------- "לא עברת" / "לא הגעת" נסגרות כשהטיפול הסתיים (FIX33, החלטה 1033) ----------------

def _result_alert(db, mr: MakeupRequest) -> Notification:
    [n] = [n for n in _notes(db, mr.debt.student, "result") if n.ref_id == mr.id and n.needs_action]
    return n


def test_failed_alert_handled_when_a_new_request_is_opened(db):
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    mk.set_result(db, mr, "failed", _user(db, SEC))
    n = _result_alert(db, mr)
    assert n.handled_at is None and mr.debt.status == DebtStatus.open
    pl.request_makeup(db, mr.debt, _slot(db), "מחלה", None, _user(db, SEC))
    assert n.handled_at is not None
    db.rollback()


def test_no_show_alert_handled_when_a_day_is_picked(db):
    mr = _pending(db)
    pl.decide(db, [mr], _user(db, COORD), True, None)
    mk.set_result(db, mr, "no_show", _user(db, SEC), reason="חולה")
    n = _result_alert(db, mr)
    assert n.handled_at is None
    pl.pick(db, mr, _slot(db), _user(db, SEC))
    assert n.handled_at is not None
    db.rollback()


@pytest.mark.parametrize("how", ["cancel", "close"])
def test_result_alert_handled_when_the_duty_is_closed(db, how):
    mr = _pending(db)
    coord = _user(db, COORD)
    pl.decide(db, [mr], coord, True, None)
    mk.set_result(db, mr, "failed", _user(db, SEC))
    n = _result_alert(db, mr)
    if how == "cancel":
        mk.cancel_debt(db, mr.debt, _user(db, SEC), "בוטל")
    else:
        mk.close_manually(db, mr.debt, coord, "פטור")
    assert n.handled_at is not None
    db.rollback()


# ---------------- התראה למרכזת על בקשת השלמה (FIX33, החלטות 1035, 1036) ----------------

def _clean_request_notes(db):
    db.query(Notification).filter(Notification.kind == "makeup_request_new").delete()
    db.flush()


def test_regular_request_is_once_in_the_daily_digest(db):
    """החלטה 205: הבקשה מופיעה בסיכום היומי פעם אחת, דרך "בקשות ממתינות", ולא גם כהתראה."""
    from app.services import digest
    _clean_request_notes(db)
    mr = _pending(db)
    coord = _user(db, COORD)
    [n] = _notes(db, coord, "makeup_request_new")
    assert n.channel.value == "in_app" and n.delivery.value == "immediate"
    assert n.id not in {it.notification_id for it in digest.collect(db, coord)}
    assert mr.id in {r["id"] for a in home.action_items(db, coord) if a["type"] == "eligibility"
                     for r in a["data"]["rows"]}
    db.rollback()


def test_requests_of_two_students_merge_with_names_and_a_general_title(db):
    _clean_request_notes(db)
    mr1, mr2 = _pending(db, reason="מחלה"), _pending(db, reason="מחלה")
    [n] = _notes(db, _user(db, COORD), "makeup_request_new")
    lines = (n.body or "").splitlines()
    assert n.title == "בקשות השלמה חדשות"
    assert len(lines) == 2
    assert lines[0].startswith(mr1.debt.student.full_name) and lines[1].startswith(mr2.debt.student.full_name)
    db.rollback()


def test_single_request_keeps_the_student_name_in_the_title(db):
    _clean_request_notes(db)
    mr = _pending(db)
    [n] = _notes(db, _user(db, COORD), "makeup_request_new")
    assert n.title == f"בקשת השלמה: {mr.debt.student.full_name}"
def test_substitute_of_substitute_gets_the_request(db):
    """FIX35 (החלטה 1045): מרים לא זמינה ← דבורה, וגם דבורה לא זמינה ← אסתר. הבקשה מגיעה לאסתר והיא מאשרת."""
    from app.security import acting_ids
    from app.services import makeup_requests as mreq
    miriam, dvora, esther = (_user(db, u) for u in (COORD, "dvora", "esther"))
    db.query(Availability).delete()
    until = today() + timedelta(days=3)
    db.add(Availability(user_id=miriam.id, unavailable_until=until, substitute_id=dvora.id))
    db.add(Availability(user_id=dvora.id, unavailable_until=until, substitute_id=esther.id))
    db.flush()
    mr = _pending(db)
    assert [u.id for u in pl.approvers(db, mr.debt)] == [miriam.id, dvora.id, esther.id]
    assert [u.id for u in mreq._approvers(db, mr.debt)] == [miriam.id, dvora.id, esther.id]
    assert _notes(db, esther, "makeup_request_new")
    ids = acting_ids(db, esther)
    assert {miriam.id, dvora.id} <= ids
    assert any(r["id"] == mr.id for it in home.p_eligibility(db, esther, ids) for r in it["data"]["rows"])
    pl.decide(db, [mr], esther, True, None)
    assert mr.status == MRStatus.placed
    db.rollback()


# ---------------- בקשת החלפה או ביטול של שיבוץ: פעם אחת בסיכום היומי (FIX47, החלטה 1160) ----------------

@pytest.mark.parametrize("how", ["change", "cancel"])
def test_slot_change_request_is_once_in_the_daily_digest(db, how):
    from app.services import digest
    mr = _pending(db)
    coord = _user(db, COORD)
    pl.decide(db, [mr], coord, True, None)
    db.query(Notification).filter(Notification.kind == "makeup_change_new").delete()
    db.flush()
    if how == "change":
        assert pl.pick(db, mr, _slot(db), _user(db, SEC))["result"] == "change_requested"
    else:
        assert pl.withdraw(db, mr, _user(db, SEC), "לא אוכל")["result"] == "change_requested"
    [n] = _notes(db, coord, "makeup_change_new")
    assert n.channel.value == "in_app" and n.delivery.value == "immediate"
    assert n.id not in {it.notification_id for it in digest.collect(db, coord)}
    cr = pl.pending_change(db, mr)
    assert any(it["type"] == "makeup_change" and it["id"] == cr.id for it in home.action_items(db, coord))
    db.rollback()


# ---------------- FIX65 (#348, ט110): בקשה דחופה מאושרת עד יום ההשלמה עצמו (החלטה 1351) ----------------

def _urgent_request(db):
    """בקשה שמוגשת ביום הלימודים שלפני ההשלמה: נשאר יום לימודים אחד, כלומר דחופה (פחות מיומיים)."""
    st = _student(db)
    d = _duty(db, st)
    slot = _slot(db)
    on = _day_before(db, slot.date)
    with frozen(datetime.combine(on, time(8))):
        mr = pl.request_makeup(db, d, slot, "מחלה", None, _user(db, SEC))
    return mr, on


def test_urgent_request_does_not_expire_the_day_before_and_can_be_approved(db):
    mr, on = _urgent_request(db)
    assert mr.urgent
    with frozen(datetime.combine(on, time(9))):
        assert pl.expire_pending(db)["expired"] == 0  # רגילה הייתה פגה כאן
        assert mr.status == MRStatus.awaiting_eligibility
        pl.decide(db, [mr], _user(db, COORD), True, None)  # אפשר לאשר עד יום ההשלמה
    assert mr.status == MRStatus.placed
    db.rollback()


def test_urgent_request_expires_on_the_makeup_day(db):
    mr, _ = _urgent_request(db)
    with frozen(datetime.combine(mr.slot.date, time(8))):
        with pytest.raises(HTTPException) as ei:
            pl.decide(db, [mr], _user(db, COORD), True, None)
        assert ei.value.status_code == 409
        assert pl.expire_pending(db)["expired"] == 1
    assert mr.status == MRStatus.expired
    h = db.query(History).filter_by(entity_type="makeup_request", entity_id=mr.id).all()
    assert any(x.reason == "המרכזת לא אישרה עד יום ההשלמה" for x in h)
    db.rollback()


def test_regular_request_stays_regular_and_expires_the_day_before(db):
    """דחופה נקבע בהגשה: בקשה רגילה לא נהיית דחופה ביום שלפני ההשלמה, ולכן עדיין פגה בו (ט31)."""
    mr = _pending(db)
    assert not mr.urgent
    with frozen(datetime.combine(_day_before(db, mr.slot.date), time(8))):
        assert pl.expire_pending(db)["expired"] == 1
    db.rollback()


def test_changing_the_day_of_a_pending_request_sets_urgency_again(db):
    mr = _pending(db)
    near = _slot(db)
    on = _day_before(db, near.date)
    with frozen(datetime.combine(on, time(8))):
        assert pl.pick(db, mr, near, _user(db, SEC))["result"] == "pending"
    assert mr.urgent
    far = _slot(db)
    with frozen(datetime.combine(on, time(9))):
        pl.pick(db, mr, far, _user(db, SEC))
    assert not mr.urgent
    db.rollback()
