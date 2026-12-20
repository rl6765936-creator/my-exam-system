"""בדיקות שחזור (סריקה 5): מועדי השלמה מצד המזכירה, בקשות וזכאות."""
import itertools
from datetime import time

from sqlalchemy import inspect as sa_inspect

from app.clock import today
from app.models import (
    Debt, DebtReason, Event, EventParticipant, EventStatus, EventType, MakeupRequest, MakeupSlot, MRStatus,
    SlotChangeRequest, SlotStatus, Student, Subject, User,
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


def _subjects(db):
    return db.query(Subject).filter_by(coordinator_id=_user(db, COORD).id).order_by(Subject.id).all()


def _clone_exam(db, subject, student):
    """מבחן עבר חדש במקצוע, שהתלמידה משתתפת בו."""
    e0 = (db.query(Event).filter(Event.status == EventStatus.published, Event.subject_id == subject.id,
                                 Event.type == EventType.internal_exam, Event.date < today())
          .order_by(Event.id).first())
    assert e0 is not None
    cols = {c.key: getattr(e0, c.key) for c in sa_inspect(Event).column_attrs if c.key not in ("id", "created_at")}
    e = Event(**{**cols, "title": f"{e0.title} (סריקה {next(_off)})"})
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
    # מצופה: 409, כי כבר הוזנו תוצאות במועד. בפועל: 200, והתוצאה "עברה" שייכת עכשיו למועד עתידי
    assert r.status_code == 409, (r.status_code, db.get(MakeupRequest, mr1.id).status,
                                  db.get(MakeupSlot, s.id).date)


def test_cancel_session_after_results_entered(client, as_, db):
    s, mr1, mr2 = _session_with_partial_results(client, as_, db)
    r = client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(SEC), json={"reason": "בוטל"})
    db.expire_all()
    assert r.status_code == 409, (r.status_code, db.get(MakeupRequest, mr1.id).status,
                                  db.get(MakeupSlot, s.id).status)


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
    # אחרי השינוי יהיו לה 3 השלמות ביום (max_per_day=2), אבל אף אחת לא מסומנת
    assert {a.id, b.id} <= over, r.json()


# ---- 3: הוצאת מקצוע ממועד משאירה בקשת החלפה ממתינה אליו ----

def test_target_removed_leaves_pending_change_request(client, as_, db):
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
    approve = client.post(f"/api/makeup-requests/changes/{cr.id}/decide", headers=as_(COORD), json={"approve": True})
    assert cr.status == "cancelled", (cr.status, approve.status_code, approve.text)


# ---- 4: תצוגת ההשפעה לא מראה בקשות ממתינות שיאבדו את היום ----

def test_preview_hides_pending_that_lose_day(client, as_, db):
    subj = _subjects(db)[0]
    s = _session(db, [subj])
    st = _student(db, subj)
    p = _placed(db, st, subj, s, approve=False)
    new = _day(db).isoformat()
    r = client.post(f"/api/makeup-sessions/{s.id}/preview", headers=as_(SEC),
                    json={"date": new, "time": "14:30", "subject_ids": [subj.id], "event_ids": []})
    out = r.json()
    ids = {w["request_id"] for k in ("notified", "released", "over_limit") for w in out[k]}
    r2 = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC),
                      json={"date": new, "time": "14:30", "subject_ids": [subj.id], "event_ids": [], "reason": "x"})
    assert r2.status_code == 200
    db.expire_all()
    assert db.get(MakeupRequest, p.id).slot_id is None  # הבקשה אכן איבדה את היום
    assert p.id in ids, out
