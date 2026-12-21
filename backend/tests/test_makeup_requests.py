"""בקשת השלמה וזכאות (משימה M3, #148: חלקים 028–031 ו-048).

עסקי §7.1.3, §7.2.1, §12 #14; טכנולוגי §4.6, §5.6, §6, §10.2; UML §7.5, §10.5, §12.
"""
from datetime import datetime, time, timedelta

import pytest
from sqlalchemy.orm.attributes import set_committed_value

from app.clock import frozen, today
from app.models import (
    Debt, DebtReason, DebtStatus, Event, EventParticipant, EventStatus, EventType, GroupType, History,
    MakeupRequest, MakeupSlot, MRStatus, Notification, Student, Subject, User,
)
from app.services import app_settings, digest, home, jobs
from app.services import makeup as mk
from app.services import makeup_placement as pl
from app.services import makeup_sessions as ms
from app.services import makeup_requests as mr_svc
from app.services.school_calendar import SchoolDays
from app.services.util import fmt_date

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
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


# ---------------- 029: התלמידה פותחת בקשה (יום וסיבה; R4: המסלול הישן הוסר, החלטה 1410) ----------------

def _student_request(client, as_, duty_id, slot_id, who=STUDENT, reason="מחלה", text=None):
    return client.post(f"/api/me/makeups/{duty_id}/request", headers=as_(who),
                       json={"slot_id": slot_id, "reason": reason, "reason_text": text})


def test_student_opens_request_with_day_and_reason(client, as_, db):
    d, slot = _duty(db), _session(db, days=40)
    db.commit()
    r = _student_request(client, as_, d.id, slot.id)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "awaiting_eligibility"
    db.expire_all()
    mr = db.get(MakeupRequest, r.json()["request_id"])
    assert mr.debt_id == d.id and mr.slot_id == slot.id and mr.attempt_no == 1
    assert mr.opened_by_id == _user(db, STUDENT).id
    assert db.get(Debt, d.id).status == DebtStatus.in_progress
    card = _card(client, as_, d.id)
    assert card["status_label"] == "ממתינה לאישור המרכזת" and card["next_action"] == "pending"
    assert card["attempts"] == 1 and card["request_opened_at"]


def test_no_second_request_while_one_is_active(client, as_, db):
    d, slot = _duty(db), _session(db, days=41)
    db.commit()
    assert _student_request(client, as_, d.id, slot.id).status_code == 200
    assert _student_request(client, as_, d.id, slot.id).status_code == 400
    db.expire_all()
    assert db.query(MakeupRequest).filter_by(debt_id=d.id).count() == 1


def test_postponement_duty_needs_no_request(client, as_, db):
    d, slot = _duty(db, reason=DebtReason.postponement_approved), _session(db, days=42)
    db.commit()
    card = _card(client, as_, d.id)
    assert card["status_label"] == "אפשר לבחור יום השלמה" and card["next_action"] == "pick"
    assert card["reason"] == "דחייה מאושרת"
    assert _student_request(client, as_, d.id, slot.id).status_code == 400


def test_closed_duty_cannot_get_a_request(client, as_, db):
    d, slot = _duty(db), _session(db, days=43)
    mk.close_manually(db, d, _user(db, COORD), "פטור")
    db.commit()
    assert _student_request(client, as_, d.id, slot.id).status_code == 400


def test_student_cannot_open_for_another_student(client, as_, db):
    me = _user(db, STUDENT).student_id
    other = db.query(Student).filter(Student.id != me, Student.status == "active").first()
    d, slot = _duty(db, student=other), _session(db, days=44)
    db.commit()
    assert _student_request(client, as_, d.id, slot.id).status_code == 403
    assert db.query(MakeupRequest).filter_by(debt_id=d.id).count() == 0


def test_student_request_needs_day_and_reason(client, as_, db):
    d, slot = _duty(db), _session(db, days=45)
    db.commit()
    assert _student_request(client, as_, d.id, slot.id, reason=None).status_code == 400
    assert _student_request(client, as_, d.id, 999999).status_code == 404
    assert db.query(MakeupRequest).filter_by(debt_id=d.id).count() == 0


def test_old_request_route_is_gone(client, as_, db):
    """POST /makeup-requests (בלי יום ובלי סיבה) הוסר לגמרי (R4, #388, החלטה 1410): לכל תפקיד."""
    d = _duty(db)
    for who in ALL:
        r = client.post("/api/makeup-requests", headers=as_(who), json={"duty_ids": [d.id]})
        assert r.status_code in (404, 405), (who, r.status_code)
    assert db.query(MakeupRequest).filter_by(debt_id=d.id).count() == 0
    from app.main import app
    assert "/api/makeup-requests" not in app.openapi()["paths"]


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
    s_mine, s_theirs = _session(db, COORD, days=46), _session(db, OTHER_COORD, days=47)
    db.commit()
    assert _student_request(client, as_, mine.id, s_mine.id).status_code == 200
    assert _student_request(client, as_, theirs.id, s_theirs.id).status_code == 200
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
    # #400: כותרת הפריט בעברית תקינה גם ב-1
    item = next(it for it in home.action_items(db, _user(db, COORD)) if it["type"] == "eligibility")
    n = len(item["data"]["rows"])
    assert item["title"] == ("בקשת השלמה אחת" if n == 1 else f"{n} בקשות השלמה")


# ---------------- 030: המזכירות פותחת בשם התלמידה (FIX7, #207: במסלול של M4) ----------------

def _session(db, coord: str = COORD, days: int = 30) -> MakeupSlot:
    """יום השלמה שכולל את המקצוע של המרכזת, בעוד כמה ימים."""
    return ms.create_session(db, today() + timedelta(days=days), time(14, 30), [_subject_of(db, coord).id], [],
                             _user(db, SEC))


def _on_behalf(client, as_, duty_id, slot_id, who=SEC, reason="מחלה", text=None):
    return client.post(f"/api/makeup-requests/duties/{duty_id}/request", headers=as_(who),
                       json={"slot_id": slot_id, "reason": reason, "reason_text": text})


def test_secretary_opens_absent_with_day_and_reason_for_coordinator_approval(client, as_, db):
    """"נעדרה": ממתינה לאישור המרכזת, עם היום והסיבה – כמו בקשה של התלמידה, ולכן גם פגה ביום ההשלמה."""
    st = _user(db, STUDENT).student
    d, slot = _duty(db), _session(db, days=31)
    db.commit()
    r = _on_behalf(client, as_, d.id, slot.id)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "awaiting_eligibility"
    db.expire_all()
    mr = db.get(MakeupRequest, r.json()["request_id"])
    assert mr.slot_id == slot.id and mr.request_reason == "מחלה"
    assert mr.opened_by_id == _user(db, SEC).id
    h = db.query(History).filter_by(entity_type="makeup_request", entity_id=mr.id).first()
    assert h is not None and h.actor_id == _user(db, SEC).id and "מזכירות" in h.action
    # התלמידה יודעת שנפתחה בשמה בקשה
    assert db.query(Notification).filter_by(student_id=st.id, kind="makeup_request_by_secretary").count() > 0
    # המזכירות רואה את מי שפתחה ברשימת החובות של התלמידה
    rows = client.get(f"/api/students/{st.id}/debts", headers=as_(SEC)).json()
    row = next(x for x in rows if x["id"] == d.id)
    assert row["active_request"]["opened_by"] == _user(db, SEC).full_name
    # בקשה עם יום פגה כשהמרכזת לא אישרה עד היום (expire_pending מצטרף לפי היום)
    with frozen(datetime.combine(slot.date, time(8))):
        pl.expire_pending(db)
    db.expire_all()
    assert db.get(MakeupRequest, mr.id).status == MRStatus.expired


def test_secretary_on_behalf_of_failed_is_placed_without_approval(client, as_, db):
    """"לא עברה" בשם התלמידה: משובצת מיד, בלי אישור מרכזת (החלטה 312). במסלול הישן נשלחה לאישור."""
    d = _duty(db, reason=DebtReason.failed)
    a = mk.active_request(d)
    if a is not None:  # השיבוץ האוטומטי: מבטלים, כמו אחרי "לא עברה" גם בהשלמה (החלטה 715)
        mk.set_mr_status(db, a, MRStatus.cancelled, None, "בדיקה")
        mk.set_debt_status(db, d, DebtStatus.open, None)
    slot = _session(db, days=32)
    db.commit()
    r = _on_behalf(client, as_, d.id, slot.id)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "placed"
    db.expire_all()
    assert db.get(MakeupRequest, r.json()["request_id"]).slot_id == slot.id


def test_secretary_request_needs_day_and_reason(client, as_, db):
    d, slot = _duty(db), _session(db, days=33)
    db.commit()
    assert _on_behalf(client, as_, d.id, slot.id, reason=None).status_code == 400
    assert _on_behalf(client, as_, d.id, 999999).status_code == 404
    assert _on_behalf(client, as_, 999999, slot.id).status_code == 404
    assert db.query(MakeupRequest).filter_by(debt_id=d.id).count() == 0


def test_secretary_slot_options_show_days_and_reasons(client, as_, db):
    d, slot = _duty(db), _session(db, days=34)
    db.commit()
    r = client.get(f"/api/makeup-requests/duties/{d.id}/slots", headers=as_(SEC))
    assert r.status_code == 200, r.text
    assert slot.id in {s["id"] for s in r.json()["slots"]}
    assert r.json()["reasons"] and r.json()["other_reason"] == pl.OTHER_REASON


@pytest.mark.parametrize("who,expected", [(STUDENT, 403), (SEC, 200), (SUPER, 200), (COORD, 403), (KODESH, 403),
                                          (MGMT, 403)])
def test_on_behalf_request_roles(client, as_, db, who, expected):
    d, slot = _duty(db), _session(db, days=35 + ALL.index(who))
    db.commit()
    assert _on_behalf(client, as_, d.id, slot.id, who=who).status_code == expected
    r = client.get(f"/api/makeup-requests/duties/{d.id}/slots", headers=as_(who))
    assert r.status_code == expected, r.text


@pytest.mark.parametrize("who,expected", [(STUDENT, 200), (SEC, 403), (SUPER, 403), (COORD, 403), (KODESH, 403),
                                          (MGMT, 403)])
def test_open_request_roles(client, as_, db, who, expected):
    d, slot = _duty(db), _session(db, days=48 + ALL.index(who))
    db.commit()
    r = _student_request(client, as_, d.id, slot.id, who=who)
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


@pytest.mark.parametrize("who,expected", [(STUDENT, 403), (COORD, 200), (KODESH, 200), (SEC, 403), (SUPER, 403),
                                          (MGMT, 403)])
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


def test_reminder_title_shows_the_request_date_and_never_gets_stale(db):
    """FIX51: התזכורת חוזרת בכל סיכום, ולכן הכותרת כוללת את תאריך הבקשה ולא מספר ימים שקפא."""
    x = _open(db, _duty(db))[0]
    created = x.created_at.date()
    due = SchoolDays(db).add(SchoolDays(db).next_school_day(created),
                             app_settings.get("makeups.eligibility_reminder_days", db) + 1)
    with frozen(datetime.combine(due, time(7))):
        mr_svc.run_eligibility_reminders(db)
    [n] = _reminders(db, x.id)
    assert f"ממתינה מ{fmt_date(created)}" in n.title and "ימי לימודים" not in n.title
    # תזכורת פתוחה מלפני התיקון, עם מספר ימים בכותרת, מתעדכנת בריצה הבאה. תזכורת שטופלה לא משתנה
    good, old = n.title, "תזכורת: בקשת זכאות ממתינה 5 ימי לימודים – ישן"
    n.title = old
    db.flush()
    later = SchoolDays(db).add(due, 10)
    with frozen(datetime.combine(later, time(7))):
        assert mr_svc.run_eligibility_reminders(db)["reminded"] == 0
        assert [r.title for r in _reminders(db, x.id)] == [good]
        assert good in [it.title for it in digest.collect(db, _user(db, COORD))]
        n.title, n.handled_at = old, datetime.combine(later, time(7))
        db.flush()
        mr_svc.run_eligibility_reminders(db)
    assert [r.title for r in _reminders(db, x.id)] == [old]
    db.rollback()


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



# ---------------- בקשת זכאות מרובה: פעם אחת בסיכום היומי (FIX47, החלטה 1160) ----------------

def test_batch_request_is_once_in_the_daily_digest(db):
    """החלטה 205: הבקשות מופיעות בסיכום היומי פעם אחת, דרך "בקשות ממתינות", ולא גם כהתראה."""
    db.query(Notification).filter(Notification.kind == "eligibility_new").delete()
    db.flush()
    a, b = _duty(db), _duty(db)
    mrs = mr_svc.open_requests(db, [a, b], _user(db, STUDENT))
    coord = _user(db, COORD)
    [n] = db.query(Notification).filter_by(user_id=coord.id, kind="eligibility_new").all()
    assert n.channel.value == "in_app" and n.delivery.value == "immediate"
    assert n.id not in {it.notification_id for it in digest.collect(db, coord)}
    rows = {r["id"] for it in home.action_items(db, coord) if it["type"] == "eligibility" for r in it["data"]["rows"]}
    assert {mr.id for mr in mrs} <= rows
    db.rollback()
