"""FIX62 (#341): קבוצות, שיוך תלמידות וסנכרון אוטומטי – הממצאים מסריקה 7 (החלטות 1320–1329)."""
from __future__ import annotations

import uuid
from datetime import date, time, timedelta

import pytest
from fastapi.testclient import TestClient

from app.clock import today
from app.main import app
from app.models import (
    AttendanceResult, AttStatus, Clash, Event, EventParticipant, EventStatus, EventType, GroupType, History,
    HomeClass, Notification, ParticipantOrigin, PostponeRequest, PostponeStatus, Specialization, Student, User,
)
from app.services.util import with_check_digit

SEC = "sara"


def _sunday_after(d: date) -> date:
    return d + timedelta(days=(6 - d.weekday()) % 7 or 7)


BASE = _sunday_after(today() + timedelta(days=300))


class W:
    def __init__(self, db):
        self.db = db
        self.tag = uuid.uuid4().hex[:6]
        self.miriam = db.query(User).filter_by(username="miriam").one()
        self.chana = db.query(User).filter_by(username="chana").one()

    def spec(self, name):
        sp = Specialization(name=f"{name}-{self.tag}")
        self.db.add(sp)
        self.db.flush()
        return sp

    def home(self, name):
        h = HomeClass(name=f"{name}-{self.tag}")
        self.db.add(h)
        self.db.flush()
        return h

    def student(self, specs=(), home=None):
        s = Student(first_name="נועה", last_name=f"סריקה{self.tag}",
                    national_id=with_check_digit("3" + str(uuid.uuid4().int)[:7]))
        s.specializations = list(specs)
        s.home_class_id = home.id if home else None
        self.db.add(s)
        self.db.flush()
        return s

    def event(self, title, d, owner, *, spec=None, home=None, students=(), postponable=False):
        gt = GroupType.specialization if spec else (GroupType.home_class if home else GroupType.institution)
        gid = spec.id if spec else (home.id if home else None)
        e = Event(type=EventType.internal_exam, title=f"{title}-{self.tag}", date=d, time=time(9, 0),
                  group_type=gt, group_id=gid, owner_id=owner.id, status=EventStatus.published,
                  postponable=postponable)
        for s in students:
            e.participants.append(EventParticipant(student_id=s.id, origin=ParticipantOrigin.group))
        self.db.add(e)
        self.db.flush()
        return e

    def participants(self, e):
        self.db.expire_all()
        return {p.student_id: p for p in self.db.query(EventParticipant).filter_by(event_id=e.id)}


@pytest.fixture()
def w(db):
    return W(db)


@pytest.fixture()
def raw_client():
    """בלי העלאת חריגות מהשרת: 500 חוזר כתשובה ולא כחריגה בבדיקה."""
    return TestClient(app, raise_server_exceptions=False)


def _assign(client, as_, s, specs, home_id=None):
    return client.put(f"/api/students/{s.id}", headers=as_(SEC), json={
        "first_name": s.first_name, "last_name": s.last_name, "national_id": s.national_id,
        "home_class_id": home_id, "specialization_ids": [sp.id for sp in specs]})


# 1 ------------------------------------------------------------------------------------------------

def test_leaving_group_cancels_her_pending_postponement_request(client, as_, w):
    """עזיבת קבוצה מוציאה אותה מהמבחן העתידי, אבל בקשת הדחייה הממתינה שלה למבחן נשארת פתוחה.
    בהוצאה ידנית מהרשימה (change_list) הבקשה מתבטלת דרך drop_student_requests."""
    y = w.spec("דחייה")
    s = w.student([y])
    e = w.event("מבחן", BASE, w.chana, spec=y, students=[s], postponable=True)
    r = PostponeRequest(student_id=s.id, event_id=e.id, reason="מחלה", status=PostponeStatus.pending)
    w.db.add(r)
    w.db.commit()

    assert _assign(client, as_, s, []).status_code == 200
    assert s.id not in w.participants(e)  # יצאה מהמבחן

    w.db.expire_all()
    assert w.db.get(PostponeRequest, r.id).status == PostponeStatus.cancelled


# 2 ------------------------------------------------------------------------------------------------

def test_leaving_group_resolves_the_join_clash_it_created(client, as_, w):
    """צירוף ל-X יוצר התנגשות (source=join). אם היא יוצאת מ-X, ההתנגשות כבר לא קיימת, אבל נשארת
    לא פתורה ומופיעה ב"בקשות ממתינות" של המרכזת עם "הזיזי / השאירי כך"."""
    x, y = w.spec("X"), w.spec("Y")
    s = w.student([y])
    w.event("מבחן-Y", BASE, w.chana, spec=y, students=[s])
    joined = w.event("מבחן-X", BASE, w.miriam, spec=x)
    w.db.commit()

    assert _assign(client, as_, s, [x, y]).status_code == 200
    w.db.expire_all()
    assert w.db.query(Clash).filter_by(source="join", event_id=joined.id, resolved=False).count() == 1

    assert _assign(client, as_, s, [y]).status_code == 200
    assert s.id not in w.participants(joined)
    open_ = w.db.query(Clash).filter_by(source="join", event_id=joined.id, resolved=False).count()
    assert open_ == 0


# 3 ------------------------------------------------------------------------------------------------

def test_membership_impact_for_missing_student_is_404(raw_client, as_):
    r = raw_client.post("/api/students/impact?student_id=99999999", headers=as_(SEC), json={
        "first_name": "א", "last_name": "ב", "national_id": "000000018", "specialization_ids": []})
    assert r.status_code == 404, r.status_code


# 4 ------------------------------------------------------------------------------------------------

def test_group_students_with_unknown_group_type_is_not_500(raw_client, as_):
    r = raw_client.get("/api/groups/nonsense/1/students", headers=as_(SEC))
    assert r.status_code in (400, 404, 422), r.status_code


# 5 ------------------------------------------------------------------------------------------------

def test_update_student_with_missing_home_class_is_400(raw_client, as_, w):
    s = w.student()
    w.db.commit()
    r = raw_client.put(f"/api/students/{s.id}", headers=as_(SEC), json={
        "first_name": s.first_name, "last_name": s.last_name, "national_id": s.national_id,
        "home_class_id": 99999999, "specialization_ids": []})
    assert r.status_code == 400, r.status_code


def test_update_student_with_missing_specialization_is_rejected_not_recorded(raw_client, as_, w):
    """מזהה התמחות שלא קיים מסונן בשקט מהשיוך, אבל נרשם בהיסטוריה ("שינוי שיוך") ונשלח ב-joined."""
    s = w.student()
    w.db.commit()
    r = raw_client.put(f"/api/students/{s.id}", headers=as_(SEC), json={
        "first_name": s.first_name, "last_name": s.last_name, "national_id": s.national_id,
        "home_class_id": None, "specialization_ids": [99999999]})
    w.db.expire_all()
    hist = w.db.query(History).filter_by(entity_type="student", entity_id=s.id, action="שינוי שיוך").all()
    assert r.status_code == 400, r.status_code
    assert not hist, [h.new_value for h in hist]


# 6 ------------------------------------------------------------------------------------------------

def test_joined_group_note_counts_only_events_of_the_new_specialization(client, as_, w):
    """החלטה 543: מעבר כיתת אם לא שולח הודעה לתלמידה; "צורפת להתמחות" רק כשנוסף לה אירוע מההתמחות.
    כאן ההתמחות החדשה ריקה, ובכיתת האם החדשה יש מבחן מפורסם – והתלמידה מקבלת "צורפת להתמחות X · 1 אירועים"."""
    x = w.spec("ריקה")
    a, b = w.home("א"), w.home("ב")
    s = w.student(home=a)
    w.event("מבחן-ב", BASE, w.miriam, home=b)
    w.db.commit()

    assert _assign(client, as_, s, [x], home_id=b.id).status_code == 200

    w.db.expire_all()
    notes = w.db.query(Notification).filter_by(student_id=s.id, kind="joined_group").all()
    assert notes == [], [(n.title, n.body) for n in notes]


# 7 ------------------------------------------------------------------------------------------------

def test_leaving_today_does_not_drop_her_from_an_exam_with_recorded_attendance(client, as_, w):
    """החלטה 542: "אירועים שעברו לא משתנים (היסטוריה, נוכחות)". מבחן של היום שכבר הוזנה בו נוכחות נחשב
    'עתידי' (date >= today), ולכן שורת המשתתפת נמחקת ונשארת שורת נוכחות של מי שאינה ברשימה."""
    y = w.spec("היום")
    s = w.student([y])
    e = w.event("מבחן-היום", today(), w.chana, spec=y, students=[s])
    w.db.add(AttendanceResult(event_id=e.id, student_id=s.id, outcome=AttStatus.absent))
    w.db.commit()

    assert _assign(client, as_, s, []).status_code == 200

    assert s.id in w.participants(e)


# הגנה בהחלטה ----------------------------------------------------------------------------------------

def test_approving_a_request_of_a_student_not_in_the_list_is_rejected(client, as_, w):
    """בקשה ממתינה של מי שכבר לא ברשימה (למשל נתונים ישנים): האישור נדחה ולא נוצרת חובה."""
    from app.models import Debt
    y = w.spec("הגנה")
    s, other = w.student([y]), w.student([y])
    e = w.event("מבחן", BASE, w.chana, spec=y, students=[other], postponable=True)
    r = PostponeRequest(student_id=s.id, event_id=e.id, reason="מחלה", status=PostponeStatus.pending)
    w.db.add(r)
    w.db.commit()

    from app.services.postponements import decide
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        decide(w.db, r, w.chana, True, None)
    assert exc.value.status_code == 400
    w.db.rollback()
    assert w.db.get(PostponeRequest, r.id).status == PostponeStatus.pending
    assert w.db.query(Debt).filter_by(student_id=s.id, event_id=e.id).count() == 0


def test_leaving_group_keeps_join_clash_that_also_involves_other_students(client, as_, w):
    """התנגשות שנרשמה על כמה תלמידות לא נסגרת כשרק אחת מהן עוזבת."""
    x, y = w.spec("X2"), w.spec("Y2")
    s = w.student([y])
    w.event("מבחן-Y", BASE, w.chana, spec=y, students=[s])
    joined = w.event("מבחן-X", BASE, w.miriam, spec=x)
    w.db.add(Clash(event_id=joined.id, existing_event_id=None, kind="clash", subkind="same_day",
                   student_ids=[s.id, s.id + 100000], source="join"))
    w.db.commit()

    assert _assign(client, as_, s, [x, y]).status_code == 200
    assert _assign(client, as_, s, [y]).status_code == 200
    w.db.expire_all()
    multi = [c for c in w.db.query(Clash).filter_by(source="join", event_id=joined.id).all() if len(c.student_ids) > 1]
    assert multi and not multi[0].resolved


def test_joined_group_note_still_sent_for_an_event_of_the_new_specialization(client, as_, w):
    """החלטה 543 נשמרת: אירוע מפורסם של ההתמחות החדשה – הודעה אחת, והמספר סופר רק אותו."""
    x = w.spec("מלאה")
    a, b = w.home("א2"), w.home("ב2")
    s = w.student(home=a)
    w.event("מבחן-ב", BASE, w.miriam, home=b)
    w.event("מבחן-X", BASE + timedelta(days=1), w.miriam, spec=x)
    w.db.commit()

    assert _assign(client, as_, s, [x], home_id=b.id).status_code == 200
    w.db.expire_all()
    notes = w.db.query(Notification).filter_by(student_id=s.id, kind="joined_group").all()
    assert len(notes) == 1 and notes[0].body.startswith("אירוע אחד נוסף"), [(n.title, n.body) for n in notes]


def test_leaving_today_without_attendance_still_drops_her(client, as_, w):
    """מבחן של היום שעוד לא הוזנה בו נוכחות: העזיבה מוציאה אותה כרגיל."""
    y = w.spec("היום2")
    s = w.student([y])
    e = w.event("מבחן-היום", today(), w.chana, spec=y, students=[s])
    w.db.commit()

    assert _assign(client, as_, s, []).status_code == 200
    assert s.id not in w.participants(e)


def test_create_student_with_missing_specialization_is_400(raw_client, as_):
    r = raw_client.post("/api/students", headers=as_(SEC), json={
        "first_name": "א", "last_name": "ב", "national_id": with_check_digit("31234567"),
        "specialization_ids": [99999999]})
    assert r.status_code == 400, r.status_code
