"""מועדי השלמה: שינוי או ביטול אחרי תוצאות, בקשות החלפה ותצוגת ההשפעה (FIX50, #313; החלטות 1190–1193)."""
import itertools
from datetime import time, timedelta

from sqlalchemy import inspect as sa_inspect

from app.clock import today
from app.models import (
    DebtReason, Event, EventParticipant, EventStatus, EventType, MakeupRequest, MakeupSlot, MRResult, MRStatus,
    Notification, SlotChangeRequest, SlotStatus, Student, Subject, User,
)
from app.services import makeup as mk
from app.services import makeup_placement as placement
from app.services import makeup_sessions as ms
from app.services.school_calendar import SchoolDays

COORD, SEC = "miriam", "sara"
_off = itertools.count(140, 4)


def _user(db, u):
    return db.query(User).filter_by(username=u).one()


def _day(db, n=None):
    return SchoolDays(db).add(today(), n if n is not None else next(_off))


def _free_day(db, student_id):
    """יום שאין בו לתלמידה אף מבחן השלמה. ההיסט לבד לא מבטיח את זה: בדיקות מקבצים אחרים, שרצות קודם באותו
    מסד, משבצות את אותה תלמידה מהדמו במועדים משלהן (FIX81)."""
    while True:
        d = _day(db)
        if not mk.makeups_on_day(db, student_id, d):
            return d


def _subjects(db):
    return db.query(Subject).filter_by(coordinator_id=_user(db, COORD).id).order_by(Subject.id).all()


def _clone_exam(db, subject, student):
    """מבחן עבר חדש במקצוע, שהתלמידה משתתפת בו."""
    e0 = (db.query(Event).filter(Event.status == EventStatus.published, Event.subject_id == subject.id,
                                 Event.type == EventType.internal_exam, Event.date < today())
          .order_by(Event.id).first())
    assert e0 is not None
    cols = {c.key: getattr(e0, c.key) for c in sa_inspect(Event).column_attrs if c.key not in ("id", "created_at")}
    e = Event(**{**cols, "title": f"{e0.title} (FIX50 {next(_off)})"})
    db.add(e)
    db.flush()
    db.add(EventParticipant(event_id=e.id, student_id=student.id))
    db.flush()
    db.refresh(e)
    return e


def _student(db, subject):
    e0 = (db.query(Event).filter(Event.subject_id == subject.id, Event.type == EventType.internal_exam,
                                 Event.date < today()).order_by(Event.id).first())
    return db.get(Student, e0.participants[-1].student_id)


def _placed(db, st, subject, slot, approve=True):
    e = _clone_exam(db, subject, st)
    d = mk.create_debt(db, st, e, DebtReason.absent, _user(db, SEC))
    db.flush()
    mr = placement.request_makeup(db, d, slot, "מחלה", None, _user(db, SEC))
    if approve:
        placement.decide(db, [mr], mk.subject_coordinator(db, d), True, None)
    db.commit()
    return mr


def _session(db, subjects, d=None):
    s = ms.create_session(db, d or _day(db), time(14, 30), [x.id for x in subjects], [], _user(db, SEC))
    db.commit()
    return s


# ---- 1: שינוי וביטול של מועד שכבר הוזנו בו תוצאות ----

def _session_with_partial_results(client, as_, db):
    subj = _subjects(db)[0]
    s = _session(db, [subj])
    st = _student(db, subj)
    mr1 = _placed(db, st, subj, s)
    mr2 = _placed(db, st, subj, s)
    s.date = today()  # הגיע יום המועד (המשימה היומית עוד לא סימנה "התקיים")
    db.commit()
    r = client.post(f"/api/makeup-sessions/{s.id}/results", headers=as_(SEC),
                    json={"items": [{"result": "passed", "request_id": mr1.id}]})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(MakeupSlot, s.id).status == SlotStatus.published
    return s, mr1, mr2


def test_change_session_after_results_entered(client, as_, db):
    s, mr1, mr2 = _session_with_partial_results(client, as_, db)
    r = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC),
                     json={"date": _day(db).isoformat(), "time": "14:30", "subject_ids": [x.id for x in s.subjects],
                           "event_ids": [], "reason": "דחייה"})
    db.expire_all()
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "session_has_results"
    assert db.get(MakeupSlot, s.id).date == today()
    page = client.get(f"/api/makeup-sessions/{s.id}", headers=as_(SEC)).json()
    assert page["editable"] is False and page["results_open"] is True
    p = client.post(f"/api/makeup-sessions/{s.id}/preview", headers=as_(SEC),
                    json={"date": _day(db).isoformat(), "time": "14:30", "subject_ids": [x.id for x in s.subjects],
                          "event_ids": []})
    assert p.status_code == 409


def test_cancel_session_after_results_entered(client, as_, db):
    s, mr1, mr2 = _session_with_partial_results(client, as_, db)
    r = client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(SEC), json={"reason": "בוטל"})
    db.expire_all()
    assert r.status_code == 409, r.text
    assert db.get(MakeupSlot, s.id).status == SlotStatus.published
    assert db.get(MakeupRequest, mr2.id).status == MRStatus.placed  # המשובצת שעוד אין לה תוצאה לא שוחררה


def test_no_show_also_blocks_change(client, as_, db):
    subj = _subjects(db)[0]
    s = _session(db, [subj])
    st = _student(db, subj)
    mr1 = _placed(db, st, subj, s)
    _placed(db, st, subj, s)
    s.date = today()
    db.commit()
    mk.set_result(db, mr1, "no_show", _user(db, SEC), "חולה")
    db.commit()
    r = client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(SEC), json={"reason": "בוטל"})
    assert r.status_code == 409


def test_old_no_show_does_not_block_the_next_session(client, as_, db):
    """תוצאת "לא הגיעה" ממועד קודם נשארת על הבקשה כשהיא משובצת למועד חדש. המועד החדש עדיין ניתן לשינוי."""
    subj = _subjects(db)[0]
    s = _session(db, [subj])
    mr = _placed(db, _student(db, subj), subj, s)
    mr.result = MRResult.no_show
    db.commit()
    assert client.get(f"/api/makeup-sessions/{s.id}", headers=as_(SEC)).json()["editable"] is True
    r = client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(SEC), json={"reason": "בוטל"})
    assert r.status_code == 200, r.text


def test_past_session_is_locked_before_the_daily_job(client, as_, db):
    subj = _subjects(db)[0]
    s = _session(db, [subj])
    s.date = today() - timedelta(days=1)
    db.commit()
    assert client.get(f"/api/makeup-sessions/{s.id}", headers=as_(SEC)).json()["editable"] is False
    r = client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(SEC), json={"reason": "בוטל"})
    assert r.status_code == 409 and r.json()["code"] == "session_past"


def test_session_today_without_results_can_still_be_cancelled(client, as_, db):
    s = _session(db, [_subjects(db)[0]], today())
    r = client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(SEC), json={"reason": "בוטל"})
    assert r.status_code == 200, r.text


# ---- 2: תצוגת ההשפעה לא מזהה חריגה מ-max_per_day כששני מבחנים באותו מועד ----

def test_preview_over_limit_two_exams_same_session(client, as_, db):
    subj = _subjects(db)[0]
    d_new = _day(db)
    s = _session(db, [subj])
    t = _session(db, [subj], d_new)
    st = _student(db, subj)
    a = _placed(db, st, subj, s)
    b = _placed(db, st, subj, s)
    _placed(db, st, subj, t)
    r = client.post(f"/api/makeup-sessions/{s.id}/preview", headers=as_(SEC),
                    json={"date": d_new.isoformat(), "time": "09:00", "subject_ids": [subj.id], "event_ids": []})
    assert r.status_code == 200, r.text
    over = {w["request_id"] for w in r.json()["over_limit"]}
    assert {a.id, b.id} <= over, r.json()  # אחרי השינוי יהיו לה 3 השלמות ביום (max_per_day=2)


def test_preview_two_exams_moving_to_empty_day_is_within_limit(client, as_, db):
    subj = _subjects(db)[0]
    s = _session(db, [subj])
    st = _student(db, subj)
    _placed(db, st, subj, s)
    _placed(db, st, subj, s)
    r = client.post(f"/api/makeup-sessions/{s.id}/preview", headers=as_(SEC),
                    json={"date": _free_day(db, st.id).isoformat(), "time": "09:00", "subject_ids": [subj.id],
                          "event_ids": []})
    assert r.json()["over_limit"] == [] and len(r.json()["notified"]) == 2


# ---- 3: הוצאת מקצוע ממועד משאירה בקשת החלפה ממתינה אליו ----

def test_target_removed_cancels_pending_change_request(client, as_, db):
    subs = _subjects(db)
    assert len(subs) >= 2
    s1, s2 = subs[0], subs[1]
    t = _session(db, [s1])
    s = _session(db, [s1, s2])
    st = _student(db, s1)
    mr = _placed(db, st, s1, t)
    res = placement.pick(db, mr, s, db.query(User).filter_by(student_id=st.id).first() or _user(db, SEC))
    db.commit()
    assert res["result"] == "change_requested"
    cr = db.query(SlotChangeRequest).filter_by(request_id=mr.id, status="pending").one()
    r = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC),
                     json={"date": s.date.isoformat(), "time": "14:30", "subject_ids": [s2.id], "event_ids": [],
                           "reason": "המקצוע הוצא"})
    assert r.status_code == 200, r.text
    db.expire_all()
    cr = db.get(SlotChangeRequest, cr.id)
    assert cr.status == "cancelled"
    approve = client.post(f"/api/makeup-requests/changes/{cr.id}/decide", headers=as_(COORD), json={"approve": True})
    assert approve.status_code == 409
    mr = db.get(MakeupRequest, mr.id)
    assert mr.slot_id == t.id and mr.status == MRStatus.placed and placement.pending_change(db, mr) is None
    n = (db.query(Notification).join(User, User.id == Notification.user_id)
         .filter(User.student_id == st.id, Notification.kind == "slot_change").order_by(Notification.id.desc()).first())
    assert n is not None and "בוטלה" in n.title and "המקצוע הוצא" in n.body


def test_matching_change_request_survives_target_change(client, as_, db):
    s1, s2 = _subjects(db)[:2]
    t = _session(db, [s1])
    s = _session(db, [s1, s2])
    st = _student(db, s1)
    mr = _placed(db, st, s1, t)
    placement.pick(db, mr, s, _user(db, SEC))
    db.commit()
    r = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC),
                     json={"date": s.date.isoformat(), "time": "14:30", "subject_ids": [s1.id], "event_ids": [],
                           "reason": "המקצוע השני הוצא"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.query(SlotChangeRequest).filter_by(request_id=mr.id).one().status == "pending"


# ---- 4: תצוגת ההשפעה לא מראה בקשות ממתינות שיאבדו את היום ----

def test_preview_shows_pending_that_lose_day(client, as_, db):
    subj = _subjects(db)[0]
    s = _session(db, [subj])
    st = _student(db, subj)
    p = _placed(db, st, subj, s, approve=False)
    new = _day(db).isoformat()
    r = client.post(f"/api/makeup-sessions/{s.id}/preview", headers=as_(SEC),
                    json={"date": new, "time": "14:30", "subject_ids": [subj.id], "event_ids": []})
    out = r.json()
    ids = {w["request_id"] for w in out["pending_released"]}
    r2 = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC),
                      json={"date": new, "time": "14:30", "subject_ids": [subj.id], "event_ids": [], "reason": "x"})
    assert r2.status_code == 200
    db.expire_all()
    assert db.get(MakeupRequest, p.id).slot_id is None  # הבקשה אכן איבדה את היום
    assert p.id in ids, out
    assert {w["request_id"] for w in r2.json()["impact"]["pending_released"]} == ids


def test_preview_time_change_keeps_pending(client, as_, db):
    subj = _subjects(db)[0]
    s = _session(db, [subj])
    _placed(db, _student(db, subj), subj, s, approve=False)
    r = client.post(f"/api/makeup-sessions/{s.id}/preview", headers=as_(SEC),
                    json={"date": s.date.isoformat(), "time": "10:00", "subject_ids": [subj.id], "event_ids": []})
    assert r.json()["pending_released"] == []
