"""בקשת השלמה וזכאות (משימה M3, #148: חלקים 028–031 ו-048).

עסקי §7.1.3, §7.2.1, §12 #14; טכנולוגי §4.6, §5.6, §6, §10.2; UML §7.5, §10.5, §12.
"""
from datetime import datetime, time, timedelta

import pytest
from sqlalchemy.orm.attributes import set_committed_value

from app.clock import frozen, today
from app.models import (
    Debt, DebtReason, DebtStatus, Event, EventParticipant, EventStatus, EventType, GroupType, History,
    MakeupRequest, MRStatus, Notification, Student, Subject, User,
)
from app.services import app_settings, digest, home, jobs
from app.services import makeup as mk
from app.services import makeup_requests as mr_svc
from app.services.school_calendar import SchoolDays

# SUPER = מזכירה עם תפקיד-על, MGMT = תפקיד-על בלבד (משתמשת הדמו "hanhala"; אין יותר תפקיד הנהלה, #201)
STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "hanhala"
OTHER_COORD = "esther"  # מרכזת (וגם מזכירה) של מקצועות אחרים
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _subject_of(db, username) -> Subject:
    return db.query(Subject).filter_by(coordinator_id=_user(db, username).id).order_by(Subject.id).first()


_counter = [0]


def _duty(db, student: Student | None = None, coord: str = COORD, reason=DebtReason.absent) -> Debt:
    """חובה חדשה על מבחן חדש שעבר, במקצוע של המרכזת. נשמרת (commit), כמו חובה אמיתית."""
    _counter[0] += 1
    student = student or _user(db, STUDENT).student
    owner = _user(db, coord)
    subj = _subject_of(db, coord)
    e = Event(type=EventType.internal_exam, title=f"מבחן בדיקה M3 #{_counter[0]}", subject_id=subj.id,
              group_type=GroupType.institution, group_id=None, date=today() - timedelta(days=10), time=time(9),
              owner_id=owner.id, typed_by_id=owner.id, status=EventStatus.published)
    db.add(e)
    db.flush()
    db.add(EventParticipant(event_id=e.id, student_id=student.id))
    db.flush()
    d = mk.create_debt(db, student, e, reason, _user(db, SEC))
    assert d is not None
    db.commit()
    return d


def _card(client, as_, duty_id):
    cards = client.get("/api/me/duties", headers=as_(STUDENT)).json()["cards"]
    return next((c for c in cards if c["id"] == duty_id), None)


# ---------------- 028: כרטיסי החובות ----------------

def _debt_with(status: DebtStatus, *request_statuses: MRStatus) -> Debt:
    d = Debt()
    set_committed_value(d, "status", status)
    reqs = []
    for s in request_statuses:
        r = MakeupRequest()
        set_committed_value(r, "status", s)
        reqs.append(r)
    set_committed_value(d, "requests", reqs)
    return d


@pytest.mark.parametrize("statuses,label,action", [
    ((), "טרם הוגשה בקשה", "request"),
    ((MRStatus.eligibility_rejected,), "טרם הוגשה בקשה", "request"),
    ((MRStatus.failed,), "טרם הוגשה בקשה", "request"),
    # M4 (החלטה 320): ממתינה לאישור – אפשר להחליף יום או לבטל; אין יותר "ממתינה לאישור המזכירות"
    ((MRStatus.awaiting_eligibility,), "ממתינה לאישור המרכזת", "pending"),
    ((MRStatus.awaiting_session_choice,), "אפשר לבחור יום השלמה", "pick"),
    ((MRStatus.expired,), "טרם הוגשה בקשה", "request"),
    ((MRStatus.placed,), "שובצת", "assigned"),
    ((MRStatus.failed, MRStatus.awaiting_eligibility), "ממתינה לאישור המרכזת", "pending"),
])
def test_student_status_is_one_mapping(statuses, label, action):
    """הסטטוסים בניסוח לתלמידה ממופים מהסטטוסים הפנימיים בפונקציה אחת (עסקי §7.2.1 #3)."""
    assert mr_svc.student_status(_debt_with(DebtStatus.in_progress, *statuses)) == (label, action)


def test_every_active_request_status_has_a_student_label():
    from app.models import ACTIVE_MR
    for s in ACTIVE_MR:
        label, _ = mr_svc.student_status(_debt_with(DebtStatus.in_progress, s))
        assert label and label != "טרם הוגשה בקשה"


def test_my_duties_shows_only_open_duties_with_card_fields(client, as_, db):
    open_d = _duty(db)
    closed = _duty(db)
    mk.close_manually(db, closed, _user(db, COORD), "עבודה חלופית")
    db.commit()
    r = client.get("/api/me/duties", headers=as_(STUDENT))
    assert r.status_code == 200, r.text
    ids = {c["id"] for c in r.json()["cards"]}
    assert open_d.id in ids and closed.id not in ids
    me = _user(db, STUDENT).student_id
    db.expire_all()
    for c in r.json()["cards"]:
        assert db.get(Debt, c["id"]).student_id == me
        assert db.get(Debt, c["id"]).status in (DebtStatus.open, DebtStatus.in_progress)
    card = next(c for c in r.json()["cards"] if c["id"] == open_d.id)
    assert card["subject"] == open_d.subject.name
    assert card["event_date"] == open_d.event.date.isoformat()
    assert card["reason"] == "נעדרת" and card["reason_code"] == "absent"
    assert card["status_label"] == "טרם הוגשה בקשה" and card["next_action"] == "request"
    assert card["attempts"] == 0 and card["request_opened_at"] is None
    # בלי היסטוריית ניסיונות בכרטיס
    assert "requests" not in card


# ---------------- 029: התלמידה פותחת בקשה ----------------

def test_student_opens_one_request_per_duty_with_shared_batch(client, as_, db):
    a, b = _duty(db), _duty(db)
    r = client.post("/api/makeup-requests", headers=as_(STUDENT), json={"duty_ids": [a.id, b.id]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["requests"]) == 2 and body["batch_id"]
    db.expire_all()
    reqs = db.query(MakeupRequest).filter(MakeupRequest.debt_id.in_([a.id, b.id])).all()
    assert len(reqs) == 2
    assert {x.status for x in reqs} == {MRStatus.awaiting_eligibility}
    assert {x.batch_id for x in reqs} == {body["batch_id"]}
    assert {x.attempt_no for x in reqs} == {1}
    assert {x.opened_by_id for x in reqs} == {_user(db, STUDENT).id}
    assert db.get(Debt, a.id).status == DebtStatus.in_progress
    card = _card(client, as_, a.id)
    assert card["status_label"] == "ממתינה לאישור המרכזת" and card["next_action"] == "pending"
    assert card["attempts"] == 1 and card["request_opened_at"]


def test_no_second_request_while_one_is_active(client, as_, db):
    a, b = _duty(db), _duty(db)
    assert client.post("/api/makeup-requests", headers=as_(STUDENT), json={"duty_ids": [a.id]}).status_code == 200
    r = client.post("/api/makeup-requests", headers=as_(STUDENT), json={"duty_ids": [b.id, a.id]})
    assert r.status_code == 400
    db.expire_all()
    # הכול או כלום: גם לחובה התקינה לא נפתחה בקשה
    assert db.query(MakeupRequest).filter_by(debt_id=b.id).count() == 0
    assert db.query(MakeupRequest).filter_by(debt_id=a.id).count() == 1


def test_postponement_duty_needs_no_request(client, as_, db):
    d = _duty(db, reason=DebtReason.postponement_approved)
    card = _card(client, as_, d.id)
    assert card["status_label"] == "אפשר לבחור יום השלמה" and card["next_action"] == "pick"
    assert card["reason"] == "דחייה מאושרת"
    r = client.post("/api/makeup-requests", headers=as_(STUDENT), json={"duty_ids": [d.id]})
    assert r.status_code == 400


def test_closed_duty_cannot_get_a_request(client, as_, db):
    d = _duty(db)
    mk.close_manually(db, d, _user(db, COORD), "פטור")
    db.commit()
    assert client.post("/api/makeup-requests", headers=as_(STUDENT), json={"duty_ids": [d.id]}).status_code == 400


def test_student_cannot_open_for_another_student(client, as_, db):
    me = _user(db, STUDENT).student_id
    other = db.query(Student).filter(Student.id != me, Student.status == "active").first()
    d = _duty(db, student=other)
    r = client.post("/api/makeup-requests", headers=as_(STUDENT), json={"duty_ids": [d.id]})
    assert r.status_code == 403
    r = client.post("/api/makeup-requests", headers=as_(STUDENT), json={"duty_ids": [d.id], "student_id": other.id})
    assert r.status_code == 403
    assert db.query(MakeupRequest).filter_by(debt_id=d.id).count() == 0


def test_empty_selection_is_400(client, as_):
    assert client.post("/api/makeup-requests", headers=as_(STUDENT), json={"duty_ids": []}).status_code == 400


def test_max_attempts_setting(db, monkeypatch):
    d = _duty(db)
    orig = app_settings.get
    monkeypatch.setattr(app_settings, "get", lambda k, db=None: 0 if k == "makeups.max_attempts" else orig(k, db))
    # 0 = ללא הגבלה (כמו ריק)
    mr_svc.open_requests(db, [d], _user(db, STUDENT))
    db.rollback()
    monkeypatch.setattr(app_settings, "get", lambda k, db=None: 1 if k == "makeups.max_attempts" else orig(k, db))
    d = db.get(Debt, d.id)
    r = mr_svc.open_requests(db, [d], _user(db, STUDENT))[0]
    mr_svc.decide_eligibility(db, [r], _user(db, COORD), False, "לא זכאית")
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        mr_svc.open_requests(db, [d], _user(db, STUDENT))
    db.rollback()


def test_each_coordinator_gets_only_her_request(client, as_, db):
    mine, theirs = _duty(db, coord=COORD), _duty(db, coord=OTHER_COORD)
    r = client.post("/api/makeup-requests", headers=as_(STUDENT), json={"duty_ids": [mine.id, theirs.id]})
    assert r.status_code == 200, r.text
    db.expire_all()
    rid = {x.debt_id: x.id for x in db.query(MakeupRequest).filter(MakeupRequest.debt_id.in_([mine.id, theirs.id]))}
    miriam_q = {x["id"] for x in client.get("/api/makeup-requests/eligibility", headers=as_(COORD)).json()}
    esther_q = {x["id"] for x in client.get("/api/makeup-requests/eligibility", headers=as_(OTHER_COORD)).json()}
    assert rid[mine.id] in miriam_q and rid[theirs.id] not in miriam_q
    assert rid[theirs.id] in esther_q and rid[mine.id] not in esther_q
    # גם בבקשות הממתינות במסך הבית
    rows = [row["id"] for it in home.action_items(db, _user(db, COORD)) if it["type"] == "eligibility"
            for row in it["data"]["rows"]]
    assert rid[mine.id] in rows and rid[theirs.id] not in rows


# ---------------- 030: המזכירות פותחת בשם התלמידה ----------------

def test_secretary_opens_on_behalf_and_who_opened_is_saved(client, as_, db):
    st = _user(db, STUDENT).student
    a, b = _duty(db), _duty(db)
    r = client.post("/api/makeup-requests", headers=as_(SEC), json={"duty_ids": [a.id, b.id], "student_id": st.id})
    assert r.status_code == 200, r.text
    assert {x["opened_by"] for x in r.json()["requests"]} == {_user(db, SEC).full_name}
    db.expire_all()
    reqs = db.query(MakeupRequest).filter(MakeupRequest.debt_id.in_([a.id, b.id])).all()
    assert {x.opened_by_id for x in reqs} == {_user(db, SEC).id}
    assert {x.status for x in reqs} == {MRStatus.awaiting_eligibility}
    h = db.query(History).filter_by(entity_type="makeup_request", entity_id=reqs[0].id).first()
    assert h is not None and h.actor_id == _user(db, SEC).id and "מזכירות" in h.action
    # התלמידה יודעת שנפתחה בשמה בקשה
    n = db.query(Notification).filter_by(student_id=st.id, kind="makeup_request_by_secretary").order_by(
        Notification.id.desc()).first()
    assert n is not None
    # המזכירות רואה את מי שפתחה ברשימת החובות של התלמידה
    rows = client.get(f"/api/students/{st.id}/debts", headers=as_(SEC)).json()
    row = next(x for x in rows if x["id"] == a.id)
    assert row["active_request"]["opened_by"] == _user(db, SEC).full_name


def test_secretary_must_choose_student_and_duties_must_be_hers(client, as_, db):
    st = _user(db, STUDENT).student
    other = db.query(Student).filter(Student.id != st.id, Student.status == "active").first()
    d = _duty(db, student=other)
    assert client.post("/api/makeup-requests", headers=as_(SEC), json={"duty_ids": [d.id]}).status_code == 400
    r = client.post("/api/makeup-requests", headers=as_(SEC), json={"duty_ids": [d.id], "student_id": st.id})
    assert r.status_code == 400
    assert db.query(MakeupRequest).filter_by(debt_id=d.id).count() == 0


@pytest.mark.parametrize("who,expected", [(STUDENT, 200), (SEC, 200), (SUPER, 200), (COORD, 403), (KODESH, 403),
                                          (MGMT, 403)])
def test_open_request_roles(client, as_, db, who, expected):
    st = _user(db, STUDENT).student
    d = _duty(db)
    body = {"duty_ids": [d.id]} if who == STUDENT else {"duty_ids": [d.id], "student_id": st.id}
    r = client.post("/api/makeup-requests", headers=as_(who), json=body)
    assert r.status_code == expected, r.text


# ---------------- 031: אישור זכאות ----------------

def _open(db, *duties, by=STUDENT) -> list[MakeupRequest]:
    out = mr_svc.open_requests(db, list(duties), _user(db, by))
    db.commit()
    return out


def test_queue_shows_previous_attempts_and_results(client, as_, db):
    d = _duty(db)
    first = _open(db, d)[0]
    mr_svc.decide_eligibility(db, [first], _user(db, COORD), True, None)
    # ניסיון ראשון: שובצה ולא עברה
    first.slot_id = None
    mk.set_mr_status(db, first, MRStatus.placed, _user(db, SEC))
    mk.set_result(db, first, "failed", _user(db, SEC))
    db.commit()
    second = _open(db, db.get(Debt, d.id))[0]
    rows = client.get("/api/makeup-requests/eligibility", headers=as_(COORD)).json()
    row = next(x for x in rows if x["id"] == second.id)
    assert row["attempt"] == 2
    assert row["student"] == d.student.full_name and row["event"] == d.event.title
    assert row["reason"] == "absent" and row["reason_label"] == "נעדרה"
    assert row["previous"] == [{"attempt": 1, "status": "failed", "result": "failed", "result_label": "לא עברה"}]


def test_bulk_approve(client, as_, db):
    a, b = _duty(db), _duty(db)
    reqs = _open(db, a, b)
    r = client.post("/api/makeup-requests/eligibility", headers=as_(COORD),
                    json={"ids": [x.id for x in reqs], "approve": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    for x in reqs:
        x = db.get(MakeupRequest, x.id)
        assert x.status == MRStatus.awaiting_session_choice
        assert x.eligibility_by_id == _user(db, COORD).id and x.eligibility_at is not None
        n = db.query(Notification).filter_by(student_id=a.student_id, kind="eligibility").order_by(
            Notification.id.desc()).first()
        assert n is not None and "אושרה" in n.title
    # בקשה בלי יום (נפתחה במסלול הישן): באישור – בוחרת יום בלי אישור נוסף
    assert _card(client, as_, a.id)["status_label"] == "אפשר לבחור יום השלמה"


def test_reject_needs_reason_one_at_a_time_and_student_does_not_see_it(client, as_, db):
    a, b = _duty(db), _duty(db)
    ra, rb = _open(db, a, b)
    url = "/api/makeup-requests/eligibility"
    assert client.post(url, headers=as_(COORD), json={"ids": [ra.id], "approve": False}).status_code == 400
    assert client.post(url, headers=as_(COORD), json={"ids": [ra.id], "approve": False, "note": "  "}).status_code == 400
    r = client.post(url, headers=as_(COORD), json={"ids": [ra.id, rb.id], "approve": False, "note": "סיבה"})
    assert r.status_code == 400
    secret = "נימוק פנימי שהתלמידה לא רואה"
    r = client.post(url, headers=as_(COORD), json={"ids": [ra.id], "approve": False, "note": secret})
    assert r.status_code == 200, r.text
    db.expire_all()
    x = db.get(MakeupRequest, ra.id)
    assert x.status == MRStatus.eligibility_rejected and x.eligibility_note == secret
    assert db.get(Debt, a.id).status == DebtStatus.open
    n = db.query(Notification).filter_by(student_id=a.student_id, kind="eligibility").order_by(
        Notification.id.desc()).first()
    assert "לא אושרה" in n.title and secret not in (n.title + (n.body or ""))
    # גם בפעמון ובכרטיס של התלמידה אין את הנימוק
    assert secret not in client.get("/api/me/notifications", headers=as_(STUDENT)).text
    assert secret not in client.get("/api/me/duties", headers=as_(STUDENT)).text
    # הנימוק נשמר בהיסטוריה
    h = db.query(History).filter_by(entity_type="makeup_request", entity_id=ra.id).order_by(History.id.desc()).first()
    assert h.reason == secret


def test_eligibility_outside_scope_is_403(client, as_, db):
    theirs = _open(db, _duty(db, coord=OTHER_COORD))[0]
    mine = _open(db, _duty(db, coord=COORD))[0]
    r = client.post("/api/makeup-requests/eligibility", headers=as_(COORD),
                    json={"ids": [mine.id, theirs.id], "approve": True})
    assert r.status_code == 403
    db.expire_all()
    assert db.get(MakeupRequest, mine.id).status == MRStatus.awaiting_eligibility


@pytest.mark.parametrize("who", [STUDENT, SEC, SUPER, MGMT, KODESH])
def test_eligibility_decide_roles(client, as_, db, who):
    mine = _open(db, _duty(db, coord=COORD))[0]
    r = client.post("/api/makeup-requests/eligibility", headers=as_(who), json={"ids": [mine.id], "approve": True})
    assert r.status_code == 403


@pytest.mark.parametrize("who,expected", [(STUDENT, 403), (COORD, 200), (KODESH, 200), (SEC, 403), (SUPER, 200),
                                          (MGMT, 200)])  # תפקיד-על רואה את כל התור (#201)
def test_eligibility_queue_roles(client, as_, who, expected):
    assert client.get("/api/makeup-requests/eligibility", headers=as_(who)).status_code == expected


def test_already_decided_is_409(client, as_, db):
    x = _open(db, _duty(db))[0]
    url = "/api/makeup-requests/eligibility"
    assert client.post(url, headers=as_(COORD), json={"ids": [x.id], "approve": True}).status_code == 200
    assert client.post(url, headers=as_(COORD), json={"ids": [x.id], "approve": True}).status_code == 409


def test_unknown_request_is_404(client, as_):
    r = client.post("/api/makeup-requests/eligibility", headers=as_(COORD), json={"ids": [99999999], "approve": True})
    assert r.status_code == 404


# ---------------- 048: תזכורת על בקשה שממתינה ----------------

def _reminders(db, mr_id):
    return db.query(Notification).filter_by(kind="eligibility_reminder", ref_type="makeup_request", ref_id=mr_id).all()


def _school_day_after(db, start, n):
    return SchoolDays(db).add(start, n)


def test_reminder_after_x_school_days(db):
    x = _open(db, _duty(db))[0]
    days = app_settings.get("makeups.eligibility_reminder_days", db)
    sd = SchoolDays(db)
    created = x.created_at.date()
    start = created if sd.is_school_day(created) else sd.next_school_day(created)
    with frozen(datetime.combine(sd.add(start, days - 1), time(7))):
        mr_svc.run_eligibility_reminders(db)
    assert _reminders(db, x.id) == []
    due = sd.add(start, days)
    with frozen(datetime.combine(due, time(7))):
        res = mr_svc.run_eligibility_reminders(db)
        again = mr_svc.run_eligibility_reminders(db)
    db.commit()
    rem = _reminders(db, x.id)
    assert res["reminded"] >= 1 and again["reminded"] == 0  # אידמפוטנטית
    assert len(rem) == 1
    n = rem[0]
    assert n.user_id == _user(db, COORD).id
    assert n.needs_action and n.delivery.value == "digest" and "תזכורת" in n.title
    # נכנסת לסיכום היומי של המרכזת, מסומנת כתזכורת
    with frozen(datetime.combine(due, time(7))):
        items = digest.collect(db, _user(db, COORD))
    assert any(it.notification_id == n.id and "תזכורת" in it.title for it in items)


def test_reminder_days_come_from_settings(db, monkeypatch):
    x = _open(db, _duty(db))[0]
    orig = app_settings.get
    monkeypatch.setattr(app_settings, "get",
                        lambda k, db=None: 1 if k == "makeups.eligibility_reminder_days" else orig(k, db))
    sd = SchoolDays(db)
    start = x.created_at.date() if sd.is_school_day(x.created_at.date()) else sd.next_school_day(x.created_at.date())
    with frozen(datetime.combine(sd.add(start, 1), time(7))):
        mr_svc.run_eligibility_reminders(db)
    db.commit()
    assert len(_reminders(db, x.id)) == 1


def test_reminder_only_on_school_days(db):
    sd = SchoolDays(db)
    d = today() + timedelta(days=1)
    while sd.is_school_day(d):
        d += timedelta(days=1)
    with frozen(datetime.combine(d, time(7))):
        res = mr_svc.run_eligibility_reminders(db)
    assert res == {"reminded": 0, "skipped": "not_school_day"}


def test_decision_marks_reminder_handled(db, monkeypatch):
    x = _open(db, _duty(db))[0]
    orig = app_settings.get
    monkeypatch.setattr(app_settings, "get",
                        lambda k, db=None: 0 if k == "makeups.eligibility_reminder_days" else orig(k, db))
    sd = SchoolDays(db)
    with frozen(datetime.combine(sd.next_school_day(today()), time(7))):
        mr_svc.run_eligibility_reminders(db)
    db.commit()
    assert _reminders(db, x.id)[0].handled_at is None
    mr_svc.decide_eligibility(db, [db.get(MakeupRequest, x.id)], _user(db, COORD), True, None)
    db.commit()
    db.expire_all()
    assert _reminders(db, x.id)[0].handled_at is not None


def test_reminder_job_is_registered():
    import app.tasks  # noqa: F401 – רישום המשימות
    spec = jobs.get("makeups.eligibility_reminders")
    assert spec.daily_time is not None


def test_lifecycle_daily_no_longer_sends_its_own_reminder():
    import inspect
    from app.services import lifecycle
    # התזכורת עברה למשימה משלה, כדי שלא תישלח פעמיים
    assert '"eligibility_reminder"' not in inspect.getsource(lifecycle.run_daily)

