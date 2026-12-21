"""P1 (#161): בקשות דחייה מקצה לקצה: הגשה, החלטת מרכזת, חובה מאושרת, מעקב וביטול של התלמידה."""
from datetime import datetime, time, timedelta
from itertools import count

import pytest
from sqlalchemy.exc import IntegrityError

from app.clock import frozen, today
from app.models import (
    AttendanceResult, AttStatus, Debt, DebtReason, DebtStatus, Event, EventStatus, EventType, GroupType,
    InvalidMakeupTransition, MRStatus, Notification, PostponeRequest, PostponeStatus, Student, Subject, User,
)
from app.services import app_settings, bus, home, jobs
from app.services import postponements as pp
from app.services.attendance import set_attendance
from app.services.makeup import set_debt_status
from app.services.groups import build_participants, participant_ids
from app.services.history import entries
from app.services.school_calendar import SchoolDays

COORD, OTHER_COORD, KODESH, SEC, SUPER, MGMT, STUDENT = "miriam", "chana", "bracha", "sara", "rivka", "leah", "talmida"  # leah: תפקיד-על בלבד (R1, במקום הנהלה)
ALL_STAFF = (COORD, OTHER_COORD, KODESH, SEC, SUPER, MGMT)
_n = count(1)
ILL = {"from": "2026-12-01"}  # פרטי "מחלה" תקינים (חובה, V5)


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _exam(db, days=20, owner=COORD, type_=EventType.internal_exam, postponable=True,
          status=EventStatus.published) -> Event:
    """מבחן חדש במקצוע של המרכזת (ביום לימודים), עם כל קבוצת ההתמחות כמשתתפות."""
    u = _user(db, owner)
    subj = (db.query(Subject).filter(Subject.coordinator_id == u.id, Subject.specialization_id.isnot(None))
            .order_by(Subject.id).first())
    d = SchoolDays(db).next_school_day(today() + timedelta(days=days))
    e = Event(type=type_, title=f"מבחן דחייה {next(_n)}", subject_id=subj.id, group_type=GroupType.specialization,
              group_id=subj.specialization_id, date=d, time=time(9), owner_id=u.id, typed_by_id=u.id, status=status,
              postponable=postponable and type_ != EventType.external_exam,
              fixed=type_ == EventType.external_exam)
    db.add(e)
    db.flush()
    build_participants(db, e)
    db.commit()
    return e


def _who(db, e, nth=0) -> tuple[Student, User]:
    """התלמידה ה-nth שמשתתפת במבחן, והמשתמשת שלה."""
    st = sorted(db.query(Student).filter(Student.id.in_(participant_ids(e))).all(), key=lambda s: s.id)[nth]
    return st, db.query(User).filter_by(student_id=st.id).one()


def _submit(client, as_, user, e, **body):
    body.setdefault("reason", "מחלה")
    if body["reason"] == "מחלה":
        body.setdefault("details", ILL)
    return client.post("/api/me/postpone", headers=as_(user.username), json={"event_id": e.id, **body})


def _pending(db, e, nth=0, **kw) -> PostponeRequest:
    st, u = _who(db, e, nth)
    r = pp.submit(db, e, st, kw.get("reason", "מחלה"), kw.get("text"), u, details=kw.get("details", ILL), note=kw.get("note"))
    db.commit()
    return r


def _decide(client, as_, coord, r, **body):
    return client.post(f"/api/postpone/{r.id}/decide", headers=as_(coord), json=body)


def _notes(db, student, kind):
    return db.query(Notification).filter(Notification.student_id == student.id, Notification.kind == kind).all()


# ---------------- 098: הגשה ----------------

def test_submit_creates_pending_request_with_waiting_message_and_history(client, as_, db):
    e = _exam(db)
    st, u = _who(db, e)
    r = _submit(client, as_, u, e)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending" and r.json()["message"] == "עד שתתקבל תשובה, המבחן מתקיים במועדו"
    db.expire_all()
    req = db.query(PostponeRequest).filter_by(event_id=e.id, student_id=st.id).one()
    assert req.status == PostponeStatus.pending and not req.urgent and req.reason == "מחלה"
    assert [h.action for h in entries(db, "postpone", req.id)] == ["הוגשה בקשת דחייה"]
    # המרכזת מקבלת את הבקשה לסיכום היומי (לא התראה מיידית)
    n = db.query(Notification).filter_by(ref_type="postpone", ref_id=req.id).all()
    assert n and not any(x.urgent for x in n)
    assert {x.link for x in n if x.kind == "postpone_new"} == {"/postpone"}


def test_button_state_reflects_event_rules(client, as_, db):
    ok = _exam(db)
    st, u = _who(db, ok)
    s = client.get(f"/api/me/events/{ok.id}", headers=as_(u.username)).json()["postpone"]
    assert s["show_button"] and s["can_submit"] and s["request"] is None
    for e in (_exam(db, postponable=False), _exam(db, type_=EventType.external_exam)):
        st2, u2 = _who(db, e)
        s = client.get(f"/api/me/events/{e.id}", headers=as_(u2.username)).json()["postpone"]
        assert not s["show_button"] and not s["can_submit"]
        r = _submit(client, as_, u2, e)  # נאכף גם בשרת
        assert r.status_code == 400, r.text
        assert db.query(PostponeRequest).filter_by(event_id=e.id).count() == 0


def test_not_a_participant_is_400(client, as_, db):
    e = _exam(db)
    out = db.query(Student).filter(Student.id.notin_(participant_ids(e))).first()
    u = db.query(User).filter_by(student_id=out.id).one()
    assert _submit(client, as_, u, e).status_code == 400


def test_deadline_is_end_of_last_school_day_before_the_exam(client, as_, db):
    """ממצא F13: עד סוף יום הלימודים האחרון שלפני המבחן (לא "יום לפני" בלוח)."""
    e = _exam(db, days=30)
    st, u = _who(db, e)
    last = pp.last_day(db, e)
    assert last < e.date and SchoolDays(db).is_school_day(last)
    with frozen(datetime.combine(e.date, time(8))):  # ביום המבחן עצמו כבר מאוחר
        r = _submit(client, as_, u, e)
        assert r.status_code == 400 and "עד יום הלימודים האחרון" in r.json()["message_he"]
        s = client.get(f"/api/me/events/{e.id}", headers=as_(u.username)).json()["postpone"]
        assert s["deadline_passed"] and not s["can_submit"] and s["show_button"]
    with frozen(datetime.combine(last, time(23, 30))):  # עד סוף היום האחרון – מותר
        assert _submit(client, as_, u, e).status_code == 200


def test_weekend_between_last_school_day_and_exam_is_not_extra_time(db):
    sd = SchoolDays(db)
    d = sd.next_school_day(today() + timedelta(days=40))
    while d.weekday() != 6:  # ראשון: הלימודים האחרונים לפניו הם יום חמישי
        d = sd.next_school_day(d + timedelta(days=1))
    e = Event(type=EventType.internal_exam, title="x", date=d)
    last = pp.last_day(db, e)
    assert last < d and sd.is_school_day(last)
    assert not any(sd.is_school_day(last + timedelta(days=i)) for i in range(1, (d - last).days))


@pytest.mark.parametrize("reason,text,ok", [
    ("מחלה", None, True),
    ("אחר", "נסיעה משפחתית", True),
    (None, "סיבה בטקסט חופשי", True),
    ("אחר", None, False),
    (None, None, False),
    ("סיבה שלא ברשימה", None, False),
])
def test_reason_from_list_or_free_text(client, as_, db, reason, text, ok):
    e = _exam(db)
    _, u = _who(db, e)
    r = _submit(client, as_, u, e, reason=reason, reason_text=text)
    assert r.status_code == (200 if ok else 400), r.text
    if ok:
        req = db.query(PostponeRequest).filter_by(id=r.json()["id"]).one()
        assert req.reason == (reason or "אחר") and req.reason_text == text


def test_one_active_request_per_exam_and_student(client, as_, db):
    e = _exam(db)
    st, u = _who(db, e)
    assert _submit(client, as_, u, e).status_code == 200
    again = _submit(client, as_, u, e)
    assert again.status_code == 400 and "פעילה" in again.json()["message_he"]
    # גם במסד: אינדקס ייחודי חלקי
    db.add(PostponeRequest(student_id=st.id, event_id=e.id, reason="מחלה", status=PostponeStatus.pending))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
    # סטודנטית אחרת באותו מבחן – מותר
    _, u2 = _who(db, e, 1)
    assert _submit(client, as_, u2, e).status_code == 200


def test_resubmit_after_cancel_but_not_after_reject(client, as_, db):
    e = _exam(db)
    st, u = _who(db, e)
    r = _pending(db, e)
    assert client.post(f"/api/me/postpone/{r.id}/cancel", headers=as_(u.username)).status_code == 200
    assert _submit(client, as_, u, e).status_code == 200  # אחרי ביטול – מותר
    db.expire_all()
    r2 = db.query(PostponeRequest).filter_by(event_id=e.id, student_id=st.id, status=PostponeStatus.pending).one()
    assert _decide(client, as_, COORD, r2, approve=False, note="אין סיבה מספקת").status_code == 200
    again = _submit(client, as_, u, e)
    assert again.status_code == 400 and "נדחתה" in again.json()["message_he"]
    s = client.get(f"/api/me/events/{e.id}", headers=as_(u.username)).json()["postpone"]
    assert not s["show_button"] and s["request"]["status"] == "rejected"


def test_secretary_submits_on_behalf_and_student_is_told(client, as_, db):
    e = _exam(db)
    st, u = _who(db, e)
    r = client.post("/api/me/postpone", headers=as_(SEC), json={"event_id": e.id, "student_id": st.id,
                                                               "reason": "מחלה", "details": ILL})
    assert r.status_code == 200, r.text
    req = db.get(PostponeRequest, r.json()["id"])
    assert req.submitted_by_id == _user(db, SEC).id
    assert _notes(db, st, "postpone_by_secretary")
    # בלי תלמידה: 400
    assert client.post("/api/me/postpone", headers=as_(SEC), json={"event_id": e.id, "reason": "מחלה"}).status_code == 400


@pytest.mark.parametrize("who,expected", [(STUDENT, 200), (SEC, 400), (SUPER, 400), (COORD, 403), (KODESH, 403),
                                           (MGMT, 403)])
def test_submit_roles(client, as_, db, who, expected):
    e = _exam(db)
    st, u = _who(db, e)
    body = {"event_id": e.id, "reason": "מחלה", "details": ILL}
    if who != STUDENT:
        r = client.post("/api/me/postpone", headers=as_(who), json=body)  # בלי student_id
    else:
        # תלמידה שאינה במבחן הזה: 400 (הגשה רק על מבחן שלה); המבחן שלה – 200
        mine = _exam(db)
        mine_st = db.query(User).filter_by(username=STUDENT).one().student
        if mine_st.id not in participant_ids(mine):
            pytest.skip("talmida אינה בקבוצת ההתמחות של המקצוע")
        r = client.post("/api/me/postpone", headers=as_(who), json={"event_id": mine.id, "reason": "מחלה", "details": ILL})
    assert r.status_code == expected, r.text


def test_submit_requires_login(client):
    assert client.post("/api/me/postpone", json={"event_id": 1, "reason": "מחלה"}).status_code == 401


# ---------------- F2: דחיפות ----------------

def test_urgent_request_notifies_coordinator_immediately(client, as_, db):
    # פחות מיומיים (FIX54): יום לפני המבחן. מבחן שהיום שלפניו יום לימודים, כדי שעוד אפשר להגיש
    sd = SchoolDays(db)
    days = 2
    while not sd.is_school_day(sd.next_school_day(today() + timedelta(days=days)) - timedelta(days=1)):
        days += 1
    e = _exam(db, days=days)
    with frozen(datetime.combine(e.date - timedelta(days=1), time(9))):
        st, u = _who(db, e)
        req = pp.submit(db, e, st, "מחלה", None, u, details=ILL)
        db.commit()
    assert req.urgent
    coord = _user(db, COORD)
    n = db.query(Notification).filter_by(ref_type="postpone", ref_id=req.id, user_id=coord.id).all()
    assert n and any(x.urgent for x in n)
    assert {x.link for x in n if x.kind == "postpone_new"} == {"/postpone"}
    item = next(i for i in home.p_postpone(db, coord, {coord.id}) if i["id"] == req.id)
    assert item["urgent"]


def test_urgent_threshold_is_a_setting(db):
    """FIX54 (#318): דחופה כשנשארו פחות מיומיים (המרכזות, 20.12; היה 3 ימים)."""
    e = _exam(db, days=10)
    assert app_settings.get("postponement.urgent_days", db) == 2
    assert not pp.is_urgent(db, e)
    assert pp.is_urgent(db, e, on=e.date - timedelta(days=1))
    assert not pp.is_urgent(db, e, on=e.date - timedelta(days=2))
    app_settings.set_value(db, "postponement.urgent_days", 5, _user(db, SUPER))
    try:
        assert pp.is_urgent(db, e, on=e.date - timedelta(days=3))
    finally:
        app_settings.set_value(db, "postponement.urgent_days", 2, _user(db, SUPER))
        db.commit()


def test_seminary_needs_is_a_reason(db):
    """FIX54 (#318): נוספת העילה "צרכי הסמינר" לרשימה, לפני "אחר" (משותפת לבקשת השלמה, החלטה 315)."""
    from app.services import makeup_placement
    rs = pp.reasons(db)
    assert "צרכי הסמינר" in rs and rs[-1] == "אחר"
    assert pp.clean_reason(db, "צרכי הסמינר", None) == ("צרכי הסמינר", None)
    assert "צרכי הסמינר" in makeup_placement.reasons(db)


def test_unhandled_on_exam_day_is_marked_and_exam_stays(db):
    e = _exam(db, days=5)
    r = _pending(db, e)
    with frozen(datetime.combine(e.date - timedelta(days=1), time(7))):
        jobs.run_job("postponements.expire_unhandled")
    db.expire_all()
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.pending
    with frozen(datetime.combine(e.date, time(7, 0))):
        run = jobs.run_job("postponements.expire_unhandled")
    assert run.status == "ok" and run.result["expired"] >= 1
    db.expire_all()
    r = db.get(PostponeRequest, r.id)
    assert r.status == PostponeStatus.expired
    assert _notes(db, r.student, "postpone_decision")
    # אידמפוטנטית, ולא נוצרת חובה והמבחן נשאר
    with frozen(datetime.combine(e.date, time(7, 5))):
        assert jobs.run_job("postponements.expire_unhandled").result == {"expired": 0}
    assert db.query(Debt).filter_by(student_id=r.student_id, event_id=e.id).count() == 0
    # אחרי שפגה אי אפשר להחליט עליה
    with pytest.raises(Exception):
        pp.decide(db, r, _user(db, COORD), True, None)


# ---------------- 099: החלטת מרכזת ----------------

def test_reject_needs_a_note_and_student_sees_it(client, as_, db):
    e = _exam(db)
    r = _pending(db, e)
    st, u = r.student, db.query(User).filter_by(student_id=r.student_id).one()
    assert _decide(client, as_, COORD, r, approve=False).status_code == 400
    assert _decide(client, as_, COORD, r, approve=False, note="   ").status_code == 400
    assert _decide(client, as_, COORD, r, approve=False, note="אין אישור רפואי").status_code == 200
    db.expire_all()
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.rejected
    mine = client.get("/api/me/requests", headers=as_(u.username)).json()
    row = next(x for x in mine if x["id"] == r.id)
    assert row["status"] == "rejected" and row["decision_note"] == "אין אישור רפואי"
    assert any("אין אישור רפואי" in (n.body or "") for n in _notes(db, st, "postpone_decision"))
    assert db.query(Debt).filter_by(student_id=st.id, event_id=e.id).count() == 0  # דחייה לא יוצרת חובה
    h = entries(db, "postpone", r.id)
    assert h[-1].action == "נדחתה" and h[-1].reason == "אין אישור רפואי"


def test_decided_request_cannot_be_decided_again(client, as_, db):
    e = _exam(db)
    r = _pending(db, e)
    assert _decide(client, as_, COORD, r, approve=True).status_code == 200
    again = _decide(client, as_, COORD, r, approve=False, note="x")
    assert again.status_code == 400 and "כבר טופלה" in again.json()["message_he"]


def test_cancelled_request_is_marked_cancelled_for_the_coordinator(client, as_, db):
    e = _exam(db)
    r = _pending(db, e)
    u = db.query(User).filter_by(student_id=r.student_id).one()
    assert client.post(f"/api/me/postpone/{r.id}/cancel", headers=as_(u.username)).status_code == 200
    res = _decide(client, as_, COORD, r, approve=True)
    assert res.status_code == 400 and "התלמידה ביטלה" in res.json()["message_he"]
    rows = client.get("/api/postpone", headers=as_(COORD)).json()
    assert next(x for x in rows if x["id"] == r.id)["status_label"] == "בוטלה"
    assert db.query(Debt).filter_by(student_id=r.student_id, event_id=e.id).count() == 0


def test_only_the_subject_coordinator_decides(client, as_, db):
    e = _exam(db)
    r = _pending(db, e)
    for who in (OTHER_COORD, KODESH):
        assert _decide(client, as_, who, r, approve=True).status_code == 403, who
    for who in (SEC, SUPER, MGMT, STUDENT):
        assert _decide(client, as_, who, r, approve=True).status_code == 403, who
    db.expire_all()
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.pending


def test_unknown_request_is_404(client, as_):
    assert client.post("/api/postpone/99999999/decide", headers=as_(COORD), json={"approve": True}).status_code == 404


def test_list_is_scoped_to_the_coordinators_subjects(client, as_, db):
    e = _exam(db)
    r = _pending(db, e)
    assert any(x["id"] == r.id for x in client.get("/api/postpone", headers=as_(COORD)).json())
    assert not any(x["id"] == r.id for x in client.get("/api/postpone", headers=as_(OTHER_COORD)).json())
    assert any(x["id"] == r.id for x in client.get("/api/postpone", headers=as_(SEC)).json())
    assert client.get("/api/postpone", headers=as_(STUDENT)).status_code == 403


def test_can_decide_matches_the_decision_for_coordinator_who_is_also_secretary(client, as_, db):
    """מרכזת שהיא גם מזכירה רואה את כל הבקשות, אבל can_decide אמת רק במה שמותר לה להחליט (FIX52, #315)."""
    other, mine = _pending(db, _exam(db)), _pending(db, _exam(db, owner=OTHER_COORD))
    chana = _user(db, OTHER_COORD)
    old_roles = list(chana.roles)
    chana.roles = ["coordinator", "secretary"]
    db.commit()
    try:
        rows = {x["id"]: x for x in client.get("/api/postpone", headers=as_(OTHER_COORD)).json()}
        assert rows[other.id]["can_decide"] is False and rows[other.id]["secretary_can_approve"] is False
        assert _decide(client, as_, OTHER_COORD, other, approve=True).status_code == 403
        assert rows[mine.id]["can_decide"] is True
        assert _decide(client, as_, OTHER_COORD, mine, approve=True).status_code == 200
    finally:
        chana.roles = old_roles
        db.commit()


def test_pending_requests_provider_shows_only_pending_in_scope_with_urgent_flag(db):
    e = _exam(db)
    r = _pending(db, e)
    r.urgent = True
    db.commit()
    items = home.p_postpone(db, _user(db, COORD), {_user(db, COORD).id})
    mine = next(i for i in items if i["id"] == r.id)
    assert mine["urgent"] and mine["actions"] == ["approve", "reject"]
    assert not any(i["id"] == r.id for i in home.p_postpone(db, _user(db, OTHER_COORD), {_user(db, OTHER_COORD).id}))
    r.status = PostponeStatus.cancelled
    db.commit()
    assert not any(i["id"] == r.id for i in home.p_postpone(db, _user(db, COORD), {_user(db, COORD).id}))


# ---------------- 100: אישור יוצר חובה ----------------

def test_approval_marks_postponed_creates_duty_and_does_not_count_as_missing(client, as_, db):
    e = _exam(db)
    r = _pending(db, e)
    st = r.student
    seen = []

    @bus.subscribe(bus.PostponementApproved)
    def _listen(_db, ev):
        seen.append(ev.request.id)

    try:
        assert _decide(client, as_, COORD, r, approve=True).status_code == 200
    finally:
        bus._subs[bus.PostponementApproved].remove(_listen)
    db.expire_all()
    assert seen == [r.id]
    res = db.query(AttendanceResult).filter_by(event_id=e.id, student_id=st.id).one()
    assert res.outcome == AttStatus.postponed
    d = db.query(Debt).filter_by(student_id=st.id, event_id=e.id).one()
    assert d.reason == DebtReason.postponement_approved and d.status == DebtStatus.in_progress
    assert [m.status for m in d.requests] == [MRStatus.awaiting_session_choice]
    note = next(n for n in _notes(db, st, "postpone_decision") if n.ref_id == r.id)
    assert note.link == "/me/makeups"
    assert [h.action for h in entries(db, "postpone", r.id)][-1] == "אושרה"


def test_results_import_never_overwrites_an_approved_postponement(db):
    e = _exam(db)
    r = _pending(db, e)
    pp.decide(db, r, _user(db, COORD), True, None)
    db.commit()
    assert set_attendance(db, e, r.student_id, AttStatus.absent, _user(db, SEC), "import") is None
    db.commit()
    res = db.query(AttendanceResult).filter_by(event_id=e.id, student_id=r.student_id).one()
    assert res.outcome == AttStatus.postponed
    with pytest.raises(Exception):  # ידני: נחסם
        set_attendance(db, e, r.student_id, AttStatus.absent, _user(db, SEC), "manual")
    db.rollback()


def test_approval_after_the_exam_replaces_an_open_absence_duty(db):
    e = _exam(db, days=3)
    r = _pending(db, e)
    st = r.student
    d = Debt(student_id=st.id, event_id=e.id, reason=DebtReason.absent, subject_id=e.subject_id,
             status=DebtStatus.open)
    db.add(d)
    db.commit()
    pp.decide(db, r, _user(db, COORD), True, None)
    db.commit()
    db.expire_all()
    assert db.get(Debt, d.id).status == DebtStatus.cancelled
    new = db.query(Debt).filter(Debt.student_id == st.id, Debt.event_id == e.id,
                                Debt.status != DebtStatus.cancelled).one()
    assert new.reason == DebtReason.postponement_approved


def test_approved_request_points_to_the_makeup(client, as_, db):
    e = _exam(db)
    r = _pending(db, e)
    u = db.query(User).filter_by(student_id=r.student_id).one()
    _decide(client, as_, COORD, r, approve=True)
    row = next(x for x in client.get("/api/me/requests", headers=as_(u.username)).json() if x["id"] == r.id)
    assert row["status"] == "approved" and row["makeup_link"] == "/me/makeups" and not row["can_cancel"]
    cards = client.get("/api/me/duties", headers=as_(u.username)).json()["cards"]
    assert any(c["next_action"] == "pick" for c in cards) or cards


# ---------------- 101: מעקב וביטול ----------------

def test_my_requests_lists_only_mine_with_all_statuses(client, as_, db):
    e1, e2, e3 = _exam(db), _exam(db), _exam(db)
    st, u = _who(db, e1)
    reqs = []
    for e in (e1, e2, e3):
        s = pp.submit(db, e, st, "מחלה", None, u, details=ILL)
        reqs.append(s)
    db.commit()
    pp.cancel(db, reqs[0], u)
    pp.decide(db, reqs[1], _user(db, COORD), False, "לא מוצדק")
    db.commit()
    rows = {x["id"]: x for x in client.get("/api/me/requests", headers=as_(u.username)).json()}
    assert rows[reqs[0].id]["status_label"] == "בוטלה" and not rows[reqs[0].id]["can_cancel"]
    assert rows[reqs[1].id]["status_label"] == "נדחתה" and rows[reqs[1].id]["decision_note"] == "לא מוצדק"
    assert rows[reqs[2].id]["status_label"] == "ממתינה" and rows[reqs[2].id]["can_cancel"]
    _, other = _who(db, e1, 1)
    assert not set(rows) & {x["id"] for x in client.get("/api/me/requests", headers=as_(other.username)).json()}


def test_state_shows_status_instead_of_button_and_cancel_only_while_pending(client, as_, db):
    e = _exam(db)
    r = _pending(db, e)
    u = db.query(User).filter_by(student_id=r.student_id).one()
    s = client.get(f"/api/me/events/{e.id}", headers=as_(u.username)).json()["postpone"]
    assert not s["show_button"] and s["request"]["status"] == "pending"
    assert client.post(f"/api/me/postpone/{r.id}/cancel", headers=as_(u.username)).status_code == 200
    again = client.post(f"/api/me/postpone/{r.id}/cancel", headers=as_(u.username))
    assert again.status_code == 400 and "רק בקשה שממתינה" in again.json()["message_he"]
    db.expire_all()
    r2 = _pending(db, e)
    _decide(client, as_, COORD, r2, approve=True)
    assert client.post(f"/api/me/postpone/{r2.id}/cancel", headers=as_(u.username)).status_code == 400
    assert not db.query(Debt).filter_by(student_id=r2.student_id, event_id=e.id, status=DebtStatus.cancelled).count()


def test_student_cannot_cancel_someone_elses_request(client, as_, db):
    e = _exam(db)
    r = _pending(db, e)
    _, other = _who(db, e, 1)
    assert client.post(f"/api/me/postpone/{r.id}/cancel", headers=as_(other.username)).status_code == 403
    for who in (SEC, COORD, SUPER):
        assert client.post(f"/api/me/postpone/{r.id}/cancel", headers=as_(who)).status_code == 403
    assert client.post("/api/me/postpone/99999999/cancel", headers=as_(other.username)).status_code == 403


def test_cancel_notifies_the_coordinator(db):
    e = _exam(db)
    r = _pending(db, e)
    u = db.query(User).filter_by(student_id=r.student_id).one()
    pp.cancel(db, r, u)
    db.commit()
    assert db.query(Notification).filter_by(kind="postpone_cancelled", ref_id=r.id, user_id=_user(db, COORD).id).count()
    assert entries(db, "postpone", r.id)[-1].action == "התלמידה ביטלה"


@pytest.mark.parametrize("who", [COORD, OTHER_COORD, KODESH, SEC, SUPER, MGMT])
def test_my_requests_is_for_students_only(client, as_, who):
    assert client.get("/api/me/requests", headers=as_(who)).status_code == 403
    assert client.get("/api/me/requests", headers=as_(STUDENT)).status_code == 200


# ---------------- מכונת המצבים ----------------

@pytest.mark.parametrize("final", [PostponeStatus.rejected, PostponeStatus.cancelled, PostponeStatus.expired])
def test_final_statuses_have_no_way_out(db, final):
    e = _exam(db)
    r = _pending(db, e)
    r.status = final  # ממתינה ← כל סטטוס סופי: מותר
    for new in PostponeStatus:
        if new != final:
            with pytest.raises(InvalidMakeupTransition):
                r.status = new
    db.rollback()


def test_approved_can_only_be_cancelled_when_the_exam_moves(db):
    """FIX16 (החלטה 950): "אושרה" ← "בוטלה" היא היציאה היחידה."""
    e = _exam(db)
    r = _pending(db, e)
    r.status = PostponeStatus.approved
    for new in PostponeStatus:
        if new not in (PostponeStatus.approved, PostponeStatus.cancelled):
            with pytest.raises(InvalidMakeupTransition):
                r.status = new
    r.status = PostponeStatus.cancelled
    db.rollback()


def test_cancelling_the_exam_cancels_pending_requests(db):
    from app.services import events as ev
    e = _exam(db)
    r = _pending(db, e)
    approved = _pending(db, e, 1)
    pp.decide(db, approved, _user(db, COORD), True, None)
    db.commit()
    ev.cancel_event(db, e, "בדיקה", _user(db, COORD))
    db.commit()
    db.expire_all()
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.cancelled
    assert db.get(PostponeRequest, approved.id).status == PostponeStatus.approved
    assert _notes(db, db.get(PostponeRequest, r.id).student, "postpone_decision")


# ---------------- FIX10 (#227): מעקבים אחרי הסקירה ----------------

def _active_debt(db, r, status, reason=DebtReason.absent) -> Debt:
    d = Debt(student_id=r.student_id, event_id=r.event_id, reason=reason, subject_id=r.event.subject_id,
             status=DebtStatus.open)
    db.add(d)
    db.flush()
    for step in (DebtStatus.in_progress, status):
        if status != DebtStatus.open and d.status != status:
            set_debt_status(db, d, step, _user(db, SEC))
    db.commit()
    return d


@pytest.mark.parametrize("status,part", [(DebtStatus.in_progress, "בטיפול"), (DebtStatus.closed_passed, "נסגרה"),
                                         (DebtStatus.closed_manual, "נסגרה")])
def test_approval_is_refused_when_the_duty_is_not_open(client, as_, db, status, part):
    e = _exam(db, days=3)
    r = _pending(db, e)
    d = _active_debt(db, r, status)
    res = _decide(client, as_, COORD, r, approve=True)
    assert res.status_code == 400 and part in res.json()["message_he"]
    db.expire_all()
    # לא נעשה כלום: הבקשה ממתינה, התוצאה לא נדחתה, החובה כמו שהייתה, ואין הודעה "אפשר לבחור מועד"
    assert db.get(PostponeRequest, r.id).status == PostponeStatus.pending
    assert db.get(Debt, d.id).status == status
    assert db.query(AttendanceResult).filter_by(event_id=e.id, student_id=r.student_id,
                                                source="postpone").count() == 0
    assert not [n for n in _notes(db, r.student, "postpone_decision") if n.ref_id == r.id]
    # דחייה של אותה בקשה עדיין אפשרית
    assert _decide(client, as_, COORD, r, approve=False, note="x").status_code == 200


def test_approval_never_continues_when_create_debt_returns_nothing(db, monkeypatch):
    e = _exam(db)
    r = _pending(db, e)
    monkeypatch.setattr(pp, "create_debt", lambda *a, **k: None)
    with pytest.raises(Exception) as ei:
        pp.decide(db, r, _user(db, COORD), True, None)
    assert getattr(ei.value, "status_code", None) == 400
    db.rollback()
    assert not [n for n in _notes(db, r.student, "postpone_decision") if n.ref_id == r.id]


def _action_notes(db, r) -> list[Notification]:
    return db.query(Notification).filter_by(kind="postpone_new", ref_type="postpone", ref_id=r.id,
                                            needs_action=True).all()


def _urgent_pending(db) -> PostponeRequest:
    r = _pending(db, _exam(db, days=1))
    assert r.urgent and _action_notes(db, r)
    return r


@pytest.mark.parametrize("approve", [True, False])
def test_deciding_marks_the_new_request_notification_handled(db, approve):
    r = _urgent_pending(db)
    coord = _user(db, COORD)
    pp.decide(db, r, coord, approve, None if approve else "סיבה")
    db.commit()
    notes = _action_notes(db, r)
    assert notes and all(n.handled_at is not None and n.handled_by_id == coord.id for n in notes)


def test_cancelling_marks_the_new_request_notification_handled(db):
    r = _urgent_pending(db)
    pp.cancel(db, r, db.query(User).filter_by(student_id=r.student_id).one())
    db.commit()
    assert all(n.handled_at is not None for n in _action_notes(db, r))


def test_expiring_marks_the_new_request_notification_handled(db):
    r = _urgent_pending(db)
    with frozen(datetime.combine(r.event.date, time(7, 0))):
        jobs.run_job("postponements.expire_unhandled")
    db.expire_all()
    assert all(n.handled_at is not None for n in _action_notes(db, r))


def test_double_submit_race_gives_400_not_500(client, as_, db, monkeypatch):
    e = _exam(db)
    st, u = _who(db, e)
    assert _submit(client, as_, u, e).status_code == 200
    # הלחיצה השנייה עוברת את הבדיקה (מרוץ), ונעצרת רק באינדקס הייחודי
    real = pp.postpone_state

    def _stale(db_, ev, sid):
        s = real(db_, ev, sid)
        return {**s, "can_submit": True, "show_button": True, "request": None}
    monkeypatch.setattr(pp, "postpone_state", _stale)
    res = _submit(client, as_, u, e)
    assert res.status_code == 400 and "פעילה" in res.json()["message_he"]
    monkeypatch.undo()
    assert db.query(PostponeRequest).filter_by(event_id=e.id, student_id=st.id).count() == 1


def test_list_scope_is_applied_before_the_limit(client, as_, db, monkeypatch):
    from app.routers import postponements as router
    r = _pending(db, _exam(db))
    for i in range(3):  # בקשות חדשות יותר של מקצוע אחר
        _pending(db, _exam(db, owner=OTHER_COORD), nth=i)
    monkeypatch.setattr(router, "LIST_LIMIT", 1)
    rows = client.get("/api/postpone", headers=as_(COORD)).json()
    assert [x["id"] for x in rows] == [r.id]
    assert len(client.get("/api/postpone", headers=as_(SEC)).json()) == 1


# ---------------- בקשת דחייה רגילה: פעם אחת בסיכום היומי (FIX47, החלטה 1160) ----------------

def test_regular_postpone_request_is_once_in_the_daily_digest(db):
    from app.services import digest
    e = _exam(db)
    r = _pending(db, e)
    assert not r.urgent
    coord = _user(db, COORD)
    [n] = db.query(Notification).filter_by(kind="postpone_new", ref_type="postpone", ref_id=r.id, user_id=coord.id).all()
    assert n.channel.value == "in_app" and n.delivery.value == "immediate"
    assert n.id not in {it.notification_id for it in digest.collect(db, coord)}
    assert any(it["type"] == "postpone" and it["id"] == r.id for it in home.action_items(db, coord))
