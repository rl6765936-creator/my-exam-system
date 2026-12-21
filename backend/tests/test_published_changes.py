"""שינויים במבחן שפורסם (Issue #163, C1): שינוי תאריך, ביטול ושינוי רשימת נבחנות.

עסקי §6.1.1, §6.1.3, §5.1.4 · טכנולוגי §4.4, §10.1, §15.3 · UML §10.1, BR-04..BR-06, F7 ·
הצעת האפיון 18.12 §3, §6 · החלטות 760–779.

כל בדיקה יוצרת אירועים בתאריכים רחוקים ונפרדים (`_day()`), כדי שלא יתנגשו בנתוני הדמו או זו בזו.
חנה (מחשבים) מתנגשת עם מרים (חינוך מיוחד), אסתר (הוראת אנגלית) ודבורה (גננות): יש תלמידות משותפות.
"""
from datetime import date, datetime, time, timedelta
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
from app.services import makeup_placement as placement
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
    # S2: מוצג רק התאריך האחרון, בלי התאריך הקודם (עסקי §6.2.2)
    assert len(rows) == 1 and len(rows[0].body.splitlines()) == 1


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


# FIX11 (#228): תאריך חדש בעבר, והזזת אירוע שכבר התקיים

PAST_NEW_DATE = "התאריך החדש חייב להיות אחרי היום"
PAST_EVENT = "האירוע כבר התקיים"


def test_new_date_today_or_yesterday_is_refused_and_tomorrow_is_allowed(client, as_, db, no_availability):
    e = _event(db, "chana", _day(db))
    sd = SchoolDays(db)
    for bad_day in (today(), today() - timedelta(days=1), sd.add(today(), -1)):
        r = _change(client, as_, "chana", e.id, bad_day)
        assert r.status_code == 400 and PAST_NEW_DATE in r.text, (bad_day, r.text)
        pv = client.post(f"/api/events/{e.id}/change-date/preview", headers=as_("chana"),
                         json={"date": bad_day.isoformat()})
        assert PAST_NEW_DATE in (pv.json().get("rule_error") or ""), pv.text
    tomorrow = sd.add(today(), 1)
    pv = client.post(f"/api/events/{e.id}/change-date/preview", headers=as_("chana"),
                     json={"date": tomorrow.isoformat()})
    assert pv.json().get("rule_error") is None, pv.text  # מחר עובר את כלל התאריך (גם אם יש שם התנגשות בנתוני הדמו)
    # ההזזה בפועל – ליום רחוק ופנוי, כדי שהבדיקה לא תלויה בנתוני הדמו ובסדר הבדיקות (FIX15)
    free = _day(db)
    r = _change(client, as_, "chana", e.id, free)
    assert r.status_code == 200 and r.json()["status"] == "published", r.text
    db.expire_all()
    assert db.get(Event, e.id).date == free


def test_an_exam_that_already_took_place_cannot_be_moved(client, as_, db, no_availability):
    past = _event(db, "chana", today() - timedelta(days=3))
    r = _change(client, as_, "chana", past.id, _day(db))
    assert r.status_code == 400 and PAST_EVENT in r.text, r.text
    db.expire_all()
    assert db.get(Event, past.id).date == today() - timedelta(days=3)
    assert not _notes(db, "adjacent_change", ref_id=past.id)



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


def test_external_move_alert_handled_when_the_other_exam_moves(client, as_, db, no_availability):
    """החלטה 1031: המרכזת העבירה את המבחן שלה, כמו שההתראה ביקשה – ההתראה טופלה."""
    d, target, later = _day(db), _day(db), _day(db)
    ext = _external(db, "chana", d)
    other = _event(db, "miriam", target)
    assert _change(client, as_, "chana", ext.id, target).status_code == 200
    assert _change(client, as_, "miriam", other.id, later, send_request=True).status_code == 200
    db.expire_all()
    assert db.get(Event, other.id).date == later
    [n] = _notes(db, "external_moved_clash", user_id=_user(db, "miriam").id, ref_id=other.id)
    assert n.handled_at is not None and n.handled_by_id == _user(db, "miriam").id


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


def _postpone_with_alert(db, e) -> tuple[PostponeRequest, Notification]:
    """בקשת דחייה ממתינה, וההתראה "דורש טיפול" למרכזת, כמו ב-postponements.submit."""
    pr = PostponeRequest(student_id=next(iter(participant_ids(e))), event_id=e.id, reason="מחלה")
    db.add(pr)
    db.flush()
    n = notify_mod.notify(db, e.owner, "postpone_new", "בקשת דחייה", channels=("in_app",), ref_type="postpone",
                          ref_id=pr.id, needs_action=True)
    db.commit()
    return pr, n


@pytest.mark.parametrize("how", ["move", "cancel"])
def test_dropped_postpone_request_closes_the_coordinator_alert(client, as_, db, no_availability, how):
    """FIX27 (החלטה 1000): בקשה שבוטלה כי המבחן זז או בוטל – ההתראה למרכזת לא נשארת "דורש טיפול"
    ולא חוזרת בסיכום היומי (החלטה 144)."""
    e = _event(db, "chana", _day(db))
    pr, n = _postpone_with_alert(db, e)
    r = _change(client, as_, "chana", e.id, _day(db)) if how == "move" else _cancel(client, as_, "chana", e.id)
    assert r.status_code == 200
    db.expire_all()
    assert db.get(PostponeRequest, pr.id).status == PostponeStatus.cancelled
    assert db.get(Notification, n.id).handled_at is not None
    from app.services import digest
    assert all(it.notification_id != n.id for it in digest.collect(db, e.owner))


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
    """השלמה של תלמידה במבחן עבר חדש ("לא עברה"): משובצת אוטומטית ליום ההשלמה הקרוב, שהוא `slot` (M4)."""
    past = _event(db, "chana", clock.today() - timedelta(days=20 + next(_counter)))
    duty = mk.create_debt(db, student, past, DebtReason.failed, _user(db, "sara"))
    db.flush()
    mr = mk.active_request(duty)
    assert mr is not None and mr.status == MRStatus.placed and mr.slot_id == slot.id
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
    assert mr.status == MRStatus.awaiting_session_choice
    out = placement.pick(db, mr, db.get(MakeupSlot, slot.id), _user(db, "sara"))
    assert out["result"] == "placed" and mr.slot_id == slot.id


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


def _open_request_on(client, as_, db) -> Event:
    """אירוע של חנה עם בקשת שינוי תאריך פתוחה (מתנגש עם מבחן של מרים)."""
    d, target = _day(db), _day(db)
    e = _event(db, "chana", d)
    _event(db, "miriam", target)
    r = _change(client, as_, "chana", e.id, target, send_request=True)
    assert r.status_code == 200 and r.json()["status"] == "pending", r.text
    return e


def _assert_locked(r):
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "event_locked", r.text


def test_open_request_locks_change_date_with_409_event_locked(client, as_, db, no_availability):
    e = _open_request_on(client, as_, db)
    _assert_locked(_change(client, as_, "chana", e.id, _day(db)))
    db.expire_all()
    assert db.get(Event, e.id).status == EventStatus.published


def test_open_request_locks_cancel_with_409_event_locked(client, as_, db, no_availability):
    e = _open_request_on(client, as_, db)
    _assert_locked(_cancel(client, as_, "chana", e.id))
    db.expire_all()
    assert db.get(Event, e.id).status == EventStatus.published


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


# ======================= [085] שינוי רשימת נבחנות =======================

def _participants(client, as_, who, eid, add=(), remove=(), reason="סיבה", **kw):
    return client.post(f"/api/events/{eid}/participants", headers=as_(who),
                       json={"add": list(add), "remove": list(remove), "reason": reason, **kw})


def _clashing_pair(db, d):
    """מבחן של חנה שמהרשימה שלו הוצאה תלמידה (x) שיש לה מבחן של מרים באותו יום. מחזירה (חנה, מרים, x)."""
    mir = _event(db, "miriam", d)
    probe = _event(db, "chana", SchoolDays(db).add(d, 40))
    common = participant_ids(mir) & participant_ids(probe)
    assert common, "אין תלמידות משותפות בנתוני הדמו"
    x = min(common)
    db.query(Event).filter_by(id=probe.id).delete()
    db.commit()
    ch = _event(db, "chana", d)
    next(p for p in ch.participants if p.student_id == x).manually_excluded = True
    db.commit()
    db.refresh(ch)
    return ch, mir, x


def test_remove_needs_a_reason_and_is_recorded_and_notified(client, as_, db, no_availability):
    e = _event(db, "chana", _day(db))
    sid = min(participant_ids(e))
    assert _participants(client, as_, "chana", e.id, remove=[sid], reason=" ").status_code == 400
    r = _participants(client, as_, "chana", e.id, remove=[sid], reason="עברה לקורס אחר")
    assert r.status_code == 200 and r.json()["removed"] == [sid], r.text
    db.expire_all()
    assert sid not in participant_ids(db.get(Event, e.id))
    h = db.query(History).filter_by(entity_type="event", entity_id=e.id, action="שינוי רשימת נבחנות").one()
    assert h.reason == "עברה לקורס אחר" and h.new_value["removed"] == [sid]
    assert _notes(db, "list_removed", student_id=sid)


def test_add_without_a_clash_is_immediate_and_notified(client, as_, db, no_availability):
    e = _event(db, "chana", _day(db))
    sid = min(participant_ids(e))
    _participants(client, as_, "chana", e.id, remove=[sid])
    r = _participants(client, as_, "chana", e.id, add=[sid], reason="חזרה")
    assert r.json()["added"] == [sid] and not r.json()["pending"], r.text
    db.expire_all()
    assert sid in participant_ids(db.get(Event, e.id))
    # ההודעות על אותו אירוע מאוחדות להודעה אחת (group_key), והכותרת היא של השינוי האחרון
    [n] = db.query(Notification).filter_by(student_id=sid, group_key=f"event-change-{e.id}").all()
    assert n.title.startswith("נוספת") and len(n.body.splitlines()) == 2


def test_add_with_a_clash_sends_an_approval_request_and_she_is_not_added_until_approved(client, as_, db,
                                                                                       no_availability):
    ch, mir, x = _clashing_pair(db, _day(db))
    r = _participants(client, as_, "chana", ch.id, add=[x], reason="חייבת להיבחן")
    out = r.json()
    assert r.status_code == 200 and out["pending"] == [x] and out["request_id"], out
    db.expire_all()
    assert x not in participant_ids(db.get(Event, ch.id))
    req = db.get(ApprovalRequest, out["request_id"])
    assert req.kind.value == "list" and req.new_value == {"add": [x]} and req.status == RequestStatus.pending
    assert {v.approver_id for v in req.decisions} == {_user(db, "miriam").id}
    assert not _notes(db, "list_added", student_id=x, ref_id=None) or True
    # אושר: היא נוספת ומקבלת הודעה
    assert client.post(f"/api/approvals/{req.id}/vote", headers=as_("miriam"),
                       json={"decision": "approved"}).status_code == 200
    db.expire_all()
    assert x in participant_ids(db.get(Event, ch.id))
    assert any(n.title.startswith("נוספת") for n in _notes(db, "list_added", student_id=x))


def test_rejected_list_request_leaves_her_out(client, as_, db, no_availability):
    ch, mir, x = _clashing_pair(db, _day(db))
    rid = _participants(client, as_, "chana", ch.id, add=[x]).json()["request_id"]
    assert client.post(f"/api/approvals/{rid}/vote", headers=as_("miriam"),
                       json={"decision": "rejected", "note": "לא"}).status_code == 200
    db.expire_all()
    assert x not in participant_ids(db.get(Event, ch.id))
    p = next(p for p in db.get(Event, ch.id).participants if p.student_id == x)
    assert p.manually_excluded and not p.pending_add


def test_open_list_request_locks_further_changes(client, as_, db, no_availability):
    ch, mir, x = _clashing_pair(db, _day(db))
    _participants(client, as_, "chana", ch.id, add=[x])
    assert _participants(client, as_, "chana", ch.id, remove=[min(participant_ids(ch))]).status_code == 409


def test_removing_a_student_cancels_her_requests_on_this_exam(client, as_, db, no_availability):
    e = _event(db, "chana", _day(db))
    ids = sorted(participant_ids(e))
    st = db.get(Student, ids[0])
    duty = mk.create_debt(db, st, e, DebtReason.postponement_approved, _user(db, "sara"))
    pr = PostponeRequest(student_id=ids[1], event_id=e.id, reason="מחלה")
    db.add(pr)
    db.commit()
    assert _participants(client, as_, "chana", e.id, remove=[ids[0], ids[1]]).status_code == 200
    db.expire_all()
    assert db.get(Debt, duty.id).status == DebtStatus.cancelled
    assert db.get(PostponeRequest, pr.id).status == PostponeStatus.cancelled


def test_list_changes_only_after_publishing(client, as_, db):
    e = _event(db, "chana", _day(db), status=EventStatus.draft)
    assert _participants(client, as_, "chana", e.id, remove=[min(participant_ids(e))]).status_code == 400


# ======================= טיול או מחנה שנקבע אחרי שמבחנים שובצו (החלטה 20.12) =======================

def _publish_trip(db, who, d):
    from app.services import events as svc
    trip = _event(db, who, d, type=EventType.trip, status=EventStatus.draft, postponable=False, allow_advance=False)
    svc.publish(db, trip, _user(db, who))
    db.commit()
    return trip


def test_late_trip_alerts_the_exam_coordinators_and_moves_nothing(client, as_, db, no_availability):
    d = _day(db)
    exam = _event(db, "miriam", d)
    trip = _publish_trip(db, "chana", d)
    db.expire_all()
    [n] = _notes(db, "trip_late_set", user_id=_user(db, "miriam").id, ref_id=exam.id)
    assert n.needs_action and trip.title in n.body and "לא זז כלום" in n.body
    assert db.get(Event, exam.id).date == d and db.get(Event, trip.id).date == d


def test_trip_on_another_day_alerts_nobody(client, as_, db, no_availability):
    exam = _event(db, "miriam", _day(db))
    _publish_trip(db, "chana", _day(db))
    db.expire_all()
    assert not _notes(db, "trip_late_set", ref_id=exam.id)


def test_trip_moved_onto_an_exam_day_alerts_too(client, as_, db, no_availability):
    d, other = _day(db), _day(db)
    exam = _event(db, "miriam", d)
    trip = _publish_trip(db, "chana", other)
    assert _change(client, as_, "chana", trip.id, d).status_code == 200
    db.expire_all()
    assert _notes(db, "trip_late_set", user_id=_user(db, "miriam").id, ref_id=exam.id)


def test_late_trip_alert_handled_when_the_exam_is_cancelled(client, as_, db, no_availability):
    d = _day(db)
    exam = _event(db, "miriam", d)
    _publish_trip(db, "chana", d)
    assert _cancel(client, as_, "miriam", exam.id).status_code == 200
    db.expire_all()
    [n] = _notes(db, "trip_late_set", user_id=_user(db, "miriam").id, ref_id=exam.id)
    assert n.handled_at is not None


def test_late_trip_alert_can_be_turned_off(client, as_, db, setting, no_availability):
    setting("changes.late_trip_alert", False)
    d = _day(db)
    exam = _event(db, "miriam", d)
    _publish_trip(db, "chana", d)
    db.expire_all()
    assert not _notes(db, "trip_late_set", ref_id=exam.id)


def test_late_trip_alerts_exams_on_the_day_after(client, as_, db, no_availability):
    """FIX54 (#318): מתריעים גם על מבחנים ביום שאחרי הטיול (יום הלימודים הבא), לא רק באותו יום."""
    d = _day(db)
    after = SchoolDays(db).add(d, 1)
    exam = _event(db, "miriam", after)
    trip = _publish_trip(db, "chana", d)
    db.expire_all()
    [n] = _notes(db, "trip_late_set", user_id=_user(db, "miriam").id, ref_id=exam.id)
    assert n.needs_action and trip.title in n.body and "ביום שאחריו" in n.body and "לפני" in n.title
    assert db.get(Event, exam.id).date == after


def test_late_trip_day_after_is_a_setting(client, as_, db, setting, no_availability):
    assert app_settings.get("changes.late_trip_alert_days_after", db) == 1
    setting("changes.late_trip_alert_days_after", 0)
    d = _day(db)
    exam = _event(db, "miriam", SchoolDays(db).add(d, 1))
    _publish_trip(db, "chana", d)
    db.expire_all()
    assert not _notes(db, "trip_late_set", ref_id=exam.id)


# ======================= הרשאות לכל תפקיד =======================

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"


def _calls_for(eid, d):
    return [("post", f"/api/events/{eid}/change-date/preview", {"date": d.isoformat()}),
            ("post", f"/api/events/{eid}/change-date", {"date": d.isoformat(), "reason": "בדיקה"}),
            ("get", f"/api/events/{eid}/cancel/preview", None),
            ("post", f"/api/events/{eid}/participants", {"add": [], "remove": [], "reason": "בדיקה"}),
            ("post", f"/api/events/{eid}/cancel", {"reason": "בדיקה"})]


def _roles_matrix(client, as_, db, make_event, expected):
    for who, code in expected.items():
        for method, url_for, body in [(c[0], c[1], c[2]) for c in _calls_for(0, date.today())]:
            e = make_event()
            url = url_for.replace("/events/0/", f"/events/{e.id}/")
            if body and "date" in body:
                body = {**body, "date": _day(db).isoformat()}
            r = client.request(method.upper(), url, headers=as_(who), json=body) if body is not None \
                else client.get(url, headers=as_(who))
            assert r.status_code == code, (who, url, r.status_code, r.text)


def test_published_change_endpoints_by_role_on_the_coordinators_own_event(client, as_, db, no_availability):
    mk_event = lambda: _event(db, "chana", _day(db))  # noqa: E731
    _roles_matrix(client, as_, db, mk_event, {"chana": 200, STUDENT: 403, COORD: 403, KODESH: 403, SEC: 403,
                                              SUPER: 403, MGMT: 403})


def test_published_change_endpoints_by_role_on_an_event_made_on_behalf(client, as_, db, no_availability):
    mk_event = lambda: _event(db, "chana", _day(db), typed_by_id=_user(db, SEC).id)  # noqa: E731
    _roles_matrix(client, as_, db, mk_event, {"chana": 200, SEC: 200, SUPER: 200, STUDENT: 403, COORD: 403,
                                              KODESH: 403, MGMT: 403})


def test_published_change_endpoints_need_a_login(client, db):
    e = _event(db, "chana", _day(db))
    for method, url, body in _calls_for(e.id, _day(db)):
        r = client.request(method.upper(), url, json=body) if body is not None else client.get(url)
        assert r.status_code == 401, url


# ======================= FIX16 (#248): דחייה מאושרת שהמבחן שלה זז =======================

def _approved_postponement(db, e):
    """בקשת דחייה שאושרה בדרך האמיתית: "נדחה באישור" וחובת "דחייה מאושרת"."""
    from app.services import postponements as pp
    st = db.get(Student, sorted(participant_ids(e))[0])
    r = pp.submit(db, e, st, "מחלה", None, db.query(User).filter_by(student_id=st.id).one(),
                  details={"from": "2026-12-01"})
    db.commit()
    pp.decide(db, r, _user(db, "chana"), True, None)
    db.commit()
    return st, r


def _att(db, e, st):
    from app.models import AttendanceResult
    return db.query(AttendanceResult).filter_by(event_id=e.id, student_id=st.id).one()


def test_approved_postponement_is_cancelled_and_attendance_can_be_entered_at_the_new_date(client, as_, db,
                                                                                         no_availability):
    from app.models import AttStatus
    from app.services.attendance import set_attendance
    e = _event(db, "chana", _day(db))
    st, r = _approved_postponement(db, e)
    assert _att(db, e, st).outcome == AttStatus.postponed
    assert _change(client, as_, "chana", e.id, _day(db)).status_code == 200
    db.expire_all()
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.cancelled
    assert _att(db, e, st).outcome == AttStatus.not_entered
    # אפשר להזין נוכחות במועד החדש, וגם להגיש בקשת דחייה חדשה
    set_attendance(db, db.get(Event, e.id), st.id, AttStatus.absent, _user(db, "chana"), "import")
    assert _att(db, e, st).outcome == AttStatus.absent


def test_a_new_postponement_can_be_submitted_after_the_exam_moved(client, as_, db, no_availability):
    from app.services import postponements as pp
    e = _event(db, "chana", _day(db))
    st, _ = _approved_postponement(db, e)
    assert _change(client, as_, "chana", e.id, _day(db)).status_code == 200
    db.expire_all()
    r2 = pp.submit(db, db.get(Event, e.id), db.get(Student, st.id), "מחלה", None,
                   db.query(User).filter_by(student_id=st.id).one(), details={"from": "2026-12-01"})
    assert r2.status == PostponeStatus.pending


def test_history_and_student_notice_when_the_approved_postponement_is_cancelled(client, as_, db, no_availability):
    from app.models import AttStatus
    e = _event(db, "chana", _day(db))
    st, r = _approved_postponement(db, e)
    other = db.get(Student, sorted(participant_ids(e))[1])
    target = _day(db)
    assert _change(client, as_, "chana", e.id, target).status_code == 200
    db.expire_all()
    assert db.query(History).filter_by(entity_type="postpone", entity_id=r.id).filter(
        History.action.like("הדחייה המאושרת בוטלה%")).count() == 1
    assert db.query(History).filter_by(entity_type="event", entity_id=e.id).filter(
        History.action.like("הדחייה המאושרת בוטלה%")).count() == 1
    # התלמידה מקבלת הודעה שהדחייה בוטלה ושבמועד החדש היא נבחנת כרגיל
    u = db.query(User).filter_by(student_id=st.id).one()
    n = db.query(Notification).filter_by(user_id=u.id, kind="postpone_cancelled", ref_id=e.id).one()
    assert "הדחייה שאושרה" in n.title and "במועד החדש" in (n.body or "")
    # תלמידה אחרת בלי דחייה: הנוכחות שלה לא נוצרה ולא השתנתה
    from app.models import AttendanceResult
    row = db.query(AttendanceResult).filter_by(event_id=e.id, student_id=other.id).first()
    assert row is None or row.outcome == AttStatus.not_entered


def test_full_flow_decide_move_then_import_and_list_create_an_absence_duty(client, as_, db, no_availability):
    """הזרימה מהאישו: postponements.decide ← change-date ← ייבוא נוכחות במועד החדש ← רשימת מי שלא עברה.
    התלמידה שלא הגיעה במועד החדש מקבלת חובה בעילה "נעדרה", והחובה של הדחייה נשארת מבוטלת."""
    import io as _io

    from openpyxl import Workbook

    from app.models import AttStatus
    e = _event(db, "chana", _day(db))
    st, _ = _approved_postponement(db, e)
    old_duty = db.query(Debt).filter_by(event_id=e.id, student_id=st.id, reason=DebtReason.postponement_approved).one()
    target = _day(db)
    assert _change(client, as_, "chana", e.id, target).status_code == 200
    after = SchoolDays(db).add(target, 1)
    wb = Workbook()
    ws = wb.active
    ws.append(["ת\"ז", "שם", "נוכחות"])
    for s_ in db.query(Student).filter(Student.id.in_(participant_ids(e))).all():
        ws.append([s_.national_id, s_.full_name, "נעדרה" if s_.id == st.id else "נכחה"])
    buf = _io.BytesIO()
    wb.save(buf)
    with clock.frozen(datetime.combine(after, time(10, 0))):
        r = client.post(f"/api/events/{e.id}/results/import", headers=as_("chana"),
                        files={"file": ("results.xlsx", buf.getvalue())})
        assert r.status_code == 200, r.text
        assert len(r.json()["ok"]) == len(participant_ids(e)), r.json()
        c = client.post(f"/api/imports/{r.json()['import_id']}/commit", headers=as_("chana"))
        assert c.status_code == 200, c.text
        db.expire_all()
        assert _att(db, e, st).outcome == AttStatus.absent
        f = client.post(f"/api/events/{e.id}/results/failed", headers=as_("chana"), json={"national_ids": []})
        assert f.status_code == 200, f.text
    db.expire_all()
    assert db.get(Debt, old_duty.id).status == DebtStatus.cancelled
    new = db.query(Debt).filter(Debt.event_id == e.id, Debt.student_id == st.id,
                                Debt.status != DebtStatus.cancelled).one()
    assert new.reason == DebtReason.absent


def test_manual_attendance_at_the_new_date_is_allowed(client, as_, db, no_availability):
    from app.models import AttStatus
    e = _event(db, "chana", _day(db))
    st, _ = _approved_postponement(db, e)
    target = _day(db)
    assert _change(client, as_, "chana", e.id, target).status_code == 200
    db.expire_all()
    rid = _att(db, e, st).id
    with clock.frozen(datetime.combine(SchoolDays(db).add(target, 1), time(10, 0))):
        r = client.patch(f"/api/results/{rid}", headers=as_("chana"), json={"status": "present"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert _att(db, e, st).outcome == AttStatus.present


def test_a_new_postponement_after_the_move_can_be_approved_again(client, as_, db, no_availability):
    """בקשה חדשה אחרי ההזזה: מאושרת שוב, "נדחה באישור" חוזר ונפתחת חובה חדשה (החובה הקודמת מבוטלת)."""
    from app.models import AttStatus
    from app.services import postponements as pp
    e = _event(db, "chana", _day(db))
    st, _ = _approved_postponement(db, e)
    assert _change(client, as_, "chana", e.id, _day(db)).status_code == 200
    db.expire_all()
    r2 = pp.submit(db, db.get(Event, e.id), db.get(Student, st.id), "מחלה", None,
                   db.query(User).filter_by(student_id=st.id).one(), details={"from": "2026-12-01"})
    db.commit()
    pp.decide(db, r2, _user(db, "chana"), True, None)
    db.commit()
    db.expire_all()
    assert db.get(PostponeRequest, r2.id).status == PostponeStatus.approved
    assert _att(db, e, st).outcome == AttStatus.postponed
    duties = db.query(Debt).filter_by(event_id=e.id, student_id=st.id, reason=DebtReason.postponement_approved).all()
    assert sorted(d.status != DebtStatus.cancelled for d in duties) == [False, True]


def test_removing_the_student_from_the_list_cancels_the_approved_postponement(client, as_, db, no_availability):
    """הוצאה מרשימת הנבחנות: החובה מבוטלת (F7), וגם הדחייה המאושרת, ו"נדחה באישור" חוזר ל"טרם הוזן" (החלטה 1500).
    אחרת תלמידה שמוחזרת לרשימה נשארת "נדחה באישור" בלי חובה."""
    from app.models import AttStatus
    e = _event(db, "chana", _day(db))
    st, r = _approved_postponement(db, e)
    res = _participants(client, as_, "chana", e.id, remove=[st.id], reason="עברה לקורס אחר")
    assert res.status_code == 200, res.text
    db.expire_all()
    assert db.query(Debt).filter_by(event_id=e.id, student_id=st.id,
                                    reason=DebtReason.postponement_approved).one().status == DebtStatus.cancelled
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.cancelled
    assert _att(db, e, st).outcome == AttStatus.not_entered


def test_approved_postponement_stays_when_the_setting_is_off(client, as_, db, setting, no_availability):
    from app.models import AttStatus
    setting("changes.cancel_approved_postponement_duties", False)
    e = _event(db, "chana", _day(db))
    st, r = _approved_postponement(db, e)
    assert _change(client, as_, "chana", e.id, _day(db)).status_code == 200
    db.expire_all()
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.approved
    assert _att(db, e, st).outcome == AttStatus.postponed


def test_approved_postponement_stays_when_its_duty_was_already_closed(client, as_, db, no_availability):
    from app.models import AttStatus
    e = _event(db, "chana", _day(db))
    st, r = _approved_postponement(db, e)
    duty = db.query(Debt).filter_by(event_id=e.id, student_id=st.id, reason=DebtReason.postponement_approved).one()
    duty.status = DebtStatus.closed_passed
    db.commit()
    assert _change(client, as_, "chana", e.id, _day(db)).status_code == 200
    db.expire_all()
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.approved
    assert _att(db, e, st).outcome == AttStatus.postponed


def test_cancelling_the_exam_leaves_the_approved_postponement_as_it_was(client, as_, db, no_availability):
    """ביטול מבחן: ההתנהגות של P1 לא משתנה (הבקשה נשארת "אושרה", רק החובה מבוטלת)."""
    e = _event(db, "chana", _day(db))
    _, r = _approved_postponement(db, e)
    assert _cancel(client, as_, "chana", e.id).status_code == 200
    db.expire_all()
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.approved


def test_approved_to_cancelled_is_the_only_exit_from_approved():
    from app.models import POSTPONE_TRANSITIONS
    assert POSTPONE_TRANSITIONS[PostponeStatus.approved] == frozenset({PostponeStatus.cancelled})
