"""מסך "מה מחכה לי היום" של המזכירות (M8, #167): שלושה חלקים לפי ההחלטה מ-20.12 (open-questions ט13), החלטות 850–859.

1. רשימות שמחכות להזנה: נוכחות, רשימת מי שלא עברה (שני השלבים של U1), ותוצאות של מועד השלמה שהתקיים.
2. ימי השלמה קרובים.
3. בקשות שלא נענו בזמן (המזכירה רשאית לאשר במקום המרכזת, #154).
"""
import itertools
from datetime import datetime, time

import pytest
from sqlalchemy import inspect as sa_inspect

from app.clock import frozen, today
from app.models import (
    Event, EventParticipant, EventStatus, EventType, ListStatus, MakeupForm, MakeupSlot, SlotStatus, Subject, User,
)
from app.services import home as hm
from app.services import makeup as mk
from app.services import makeup_placement as placement
from app.services import makeup_sessions as ms
from app.services.school_calendar import SchoolDays

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
SECTIONS = ["lists", "makeup_days", "overdue_requests"]
_n = itertools.count(1)


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _past_exam(db, list_status: ListStatus, subject_id: int | None = None) -> Event:
    """מבחן שהתקיים, עם משתתפות, במצב הרשימה שביקשנו (העתק של מבחן עבר מנתוני הדמו)."""
    q = db.query(Event).filter(Event.status == EventStatus.published, Event.type == EventType.internal_exam,
                               Event.date < today(), Event.subject_id.isnot(None))
    if subject_id is not None:
        q = q.filter(Event.subject_id == subject_id)
    e0 = q.order_by(Event.id).first()
    assert e0 is not None and e0.participants
    cols = {c.key: getattr(e0, c.key) for c in sa_inspect(Event).column_attrs if c.key not in ("id", "created_at")}
    e = Event(**{**cols, "title": f"M8 בדיקה {next(_n)}", "list_status": list_status, "list_secretary_reminded": False})
    db.add(e)
    db.flush()
    for p in e0.participants:
        db.add(EventParticipant(event_id=e.id, student_id=p.student_id))
    db.commit()
    return e


def _section(body, key):
    return next(s for s in body["sections"] if s["key"] == key)


def _ids(section, type_):
    return {i["id"] for i in section["items"] if i["type"] == type_}


def _get(client, as_, who=SEC):
    r = client.get("/api/home/secretary", headers=as_(who))
    assert r.status_code == 200, r.text
    return r.json()


# ---------- מבנה ----------

def test_three_sections_each_with_count_title_and_link(client, as_):
    body = _get(client, as_)
    assert [s["key"] for s in body["sections"]] == SECTIONS
    for s in body["sections"]:
        assert s["title"] and s["link"].startswith("/")
        assert s["count"] == len(s["items"])
    assert body["total"] == sum(s["count"] for s in body["sections"])
    assert body["empty"] == (body["total"] == 0)


def test_home_count_matches_total(client, as_):
    assert client.get("/api/home/count", headers=as_(SEC)).json()["count"] == _get(client, as_)["total"]


def test_empty_screen_flag(client, as_, monkeypatch):
    monkeypatch.setattr(hm, "SECRETARY_SECTIONS", [(k, k, "/x", lambda db, mine: []) for k in SECTIONS])
    body = _get(client, as_)
    assert body["empty"] is True and body["total"] == 0
    assert [s["count"] for s in body["sections"]] == [0, 0, 0]


def test_removed_counters_are_gone(client, as_):
    # הוחלט: שלושה חלקים בלבד. ללא שיבוץ לאישור (#153) ובלי מונים נפרדים שנשארו מהגרסה הישנה
    body = _get(client, as_)
    assert "groups" not in body
    assert not {"queue", "grad_reminder", "approvals_overdue"} & {s["key"] for s in body["sections"]}


# ---------- חלק 1: רשימות שמחכות להזנה ----------

def test_attendance_and_failed_list_waiting(client, as_, db):
    no_att = _past_exam(db, ListStatus.none)
    pending = _past_exam(db, ListStatus.pending)
    final = _past_exam(db, ListStatus.approved)
    lists = _section(_get(client, as_), "lists")
    assert no_att.id in _ids(lists, "attendance") and no_att.id not in _ids(lists, "failed_list")
    assert pending.id in _ids(lists, "failed_list") and pending.id not in _ids(lists, "attendance")
    assert final.id not in _ids(lists, "attendance") | _ids(lists, "failed_list")
    it = next(i for i in lists["items"] if i["type"] == "attendance" and i["id"] == no_att.id)
    assert it["link"] == f"/events/{no_att.id}?tab=attendance" and no_att.title in it["title"]


def test_future_or_unpublished_or_cancelled_exam_does_not_wait_for_attendance(client, as_, db):
    future = _past_exam(db, ListStatus.none)
    future.date = SchoolDays(db).add(today(), 5)
    draft = _past_exam(db, ListStatus.none)
    draft.status = EventStatus.cancelled
    db.commit()
    lists = _section(_get(client, as_), "lists")
    assert not ({future.id, draft.id} & (_ids(lists, "attendance") | _ids(lists, "failed_list")))


def test_reminded_failed_list_is_marked(client, as_, db):
    e = _past_exam(db, ListStatus.pending)
    e.list_secretary_reminded = True
    db.commit()
    it = next(i for i in _section(_get(client, as_), "lists")["items"] if i["type"] == "failed_list" and i["id"] == e.id)
    assert it["tag"]


def test_held_makeup_day_waits_for_results(client, as_, db):
    held = db.query(MakeupSlot).filter_by(status=SlotStatus.held).first()
    assert held is not None  # נתוני הדמו: מועד שעבר וממתין לתוצאות
    lists = _section(_get(client, as_), "lists")
    it = next(i for i in lists["items"] if i["type"] == "makeup_results" and i["id"] == held.id)
    assert it["link"] == f"/slots/{held.id}"


# ---------- חלק 2: ימי השלמה קרובים ----------

def _slot(db, offset) -> MakeupSlot:
    subj = db.query(Subject).filter_by(coordinator_id=_user(db, COORD).id).order_by(Subject.id).first()
    s = ms.create_session(db, SchoolDays(db).add(today(), offset), time(14, 30), [subj.id], [], _user(db, SEC))
    db.commit()
    return s


def test_upcoming_makeup_day_with_examinees_and_missing_form(client, as_, db):
    s = _slot(db, 1)
    ev = _past_exam(db, ListStatus.approved, s.subjects[0].id)  # מבחן חדש: אין חובות קיימות לנבחנות שלו
    st = ev.participants[0].student
    d = mk.create_debt(db, st, ev, mk.DebtReason.absent, _user(db, SEC))
    mr = placement.request_makeup(db, d, s, "מחלה", None, _user(db, SEC))
    # בקשה שלא אושרה פגה יום לימודים לפני ההשלמה (FIX54): המרכזת אישרה ביום הלימודים הקודם
    with frozen(datetime.combine(SchoolDays(db).add(today(), -1), time(8))):
        placement.decide(db, [mr], mk.subject_coordinator(db, d), True, None)
    db.query(MakeupForm).filter_by(event_id=ev.id).delete()
    db.commit()
    days = _section(_get(client, as_), "makeup_days")
    it = next(i for i in days["items"] if i["id"] == s.id)
    assert it["type"] == "makeup_day" and it["link"] == f"/slots/{s.id}"
    assert it["data"]["examinees"] >= 1 and it["data"]["missing_forms"] >= 1


def test_far_or_cancelled_makeup_day_not_listed(client, as_, db):
    far = _slot(db, 60)
    gone = _slot(db, 2)
    ms.cancel_session(db, gone, "בדיקה", _user(db, SEC))
    db.commit()
    ids = {i["id"] for i in _section(_get(client, as_), "makeup_days")["items"]}
    assert far.id not in ids and gone.id not in ids


# ---------- הרשאות (כל תפקיד) ----------

@pytest.mark.parametrize("who,code", [(STUDENT, 403), (COORD, 403), (KODESH, 403), (MGMT, 403), (SEC, 200), (SUPER, 200)])
def test_permissions(client, as_, who, code):
    assert client.get("/api/home/secretary", headers=as_(who)).status_code == code
    assert client.get("/api/home/secretary", headers={}).status_code == 401
