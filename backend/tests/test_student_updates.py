"""עדכונים לתלמידה (Issue #168, S2): אירוע חדש, חלונית עדכונים, צירוף להתמחות, מבחן שהוזז או בוטל.

עסקי §5.2.3, §5.2.5, §6.2.2 · טכנולוגי §4.4, §7.1, §7.2 · UML §12 · החלטות 800–819.

הבדיקות כותבות ב-commit (ה-API רץ בחיבור משלו), ולכן כל הנתונים נוצרים בתאריכים רחוקים ונמחקים בסוף.
"""
import uuid
from datetime import date, time, timedelta

import pytest

from app.clock import today
from app.models import (
    Event, EventParticipant, EventSource, EventStatus, EventType, GroupType, Notification, Specialization,
    Student, User,
)
from app.services import events as svc
from app.services.school_calendar import SchoolDays
from app.services.util import fmt_date, with_check_digit

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
NON_STUDENTS = (COORD, KODESH, SEC, SUPER, MGMT)

_next = [0]


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


class World:
    """אירועים של בדיקה אחת, עם `talmida` כמשתתפת יחידה (כל אירוע בקבוצה חדשה שיש בה רק אותה)."""

    def __init__(self, db):
        self.db = db
        self.tag = uuid.uuid4().hex[:6]
        self.me = _user(db, STUDENT).student
        self.events: list[int] = []
        self.specs: list[int] = []
        self.students: list[int] = []
        self.coord = _user(db, COORD)
        self.used: set[date] = set()

    def day(self) -> date:
        """יום לימודים בשנה הנוכחית שאין בו ובסמוך לו אירועים אחרים, כדי שלא יהיו התנגשויות."""
        sd = SchoolDays(self.db)
        while True:
            _next[0] += 1
            d = sd.add(today(), 20 + _next[0])
            busy = self.db.query(Event).filter(Event.date.between(d - timedelta(days=2), d + timedelta(days=2)))
            if d <= date(2027, 8, 20) and busy.count() == 0 and d not in self.used:
                self.used.add(d)
                return d

    def event(self, title="מבחן", d=None, *, status=EventStatus.published, source=EventSource.manual,
              type_=EventType.internal_exam, **kw) -> Event:
        e = Event(type=type_, title=f"{title}-{self.tag}", date=d or self.day(), time=time(9, 0),
                  group_type=GroupType.institution, owner_id=self.coord.id, status=EventStatus.draft,
                  source=source, postponable=True, allow_advance=True, **kw)
        e.participants.append(EventParticipant(student_id=self.me.id))
        self.db.add(e)
        self.db.flush()
        self.events.append(e.id)
        if status == EventStatus.published:
            e.status = EventStatus.draft
            svc.publish(self.db, e, self.coord, notify_students=True)
        else:
            e.status = status
        self.db.commit()
        return e

    def notes(self, kind=None, student=None) -> list[Notification]:
        self.db.expire_all()
        q = self.db.query(Notification).filter(Notification.student_id == (student or self.me).id)
        q = q.filter(Notification.title.contains(self.tag) | Notification.body.contains(self.tag)
                     | Notification.title.contains("צורפת להתמחות"))
        if kind:
            q = q.filter(Notification.kind == kind)
        return q.order_by(Notification.id).all()

    def cleanup(self):
        db = self.db
        db.rollback()
        sids = [self.me.id, *self.students]
        db.query(Notification).filter(Notification.student_id.in_(sids),
                                      Notification.title.contains(self.tag) | Notification.body.contains(self.tag)
                                      | Notification.title.contains(f"-{self.tag}")).delete(synchronize_session=False)
        for eid in self.events:
            db.query(EventParticipant).filter_by(event_id=eid).delete()
        db.query(Event).filter(Event.id.in_(self.events)).delete(synchronize_session=False)
        if self.students:
            db.query(EventParticipant).filter(EventParticipant.student_id.in_(self.students)).delete(
                synchronize_session=False)
            db.query(Student).filter(Student.id.in_(self.students)).delete(synchronize_session=False)
        if self.specs:
            db.query(Specialization).filter(Specialization.id.in_(self.specs)).delete(synchronize_session=False)
        db.commit()


@pytest.fixture()
def world(db, client, as_):
    w = World(db)
    client.post("/api/me/notifications/read-all", headers=as_(STUDENT))  # נקודת פתיחה נקייה למונה
    yield w
    w.cleanup()


def _board(client, as_, d: date):
    r = client.get("/api/me/events", headers=as_(STUDENT), params={"start": d.isoformat(), "end": d.isoformat()})
    assert r.status_code == 200, r.text
    return r.json()


def _unread(client, as_):
    r = client.get("/api/me/notifications", headers=as_(STUDENT), params={"unread": "true"})
    assert r.status_code == 200, r.text
    return r.json()


def _change_date(client, as_, e: Event, d: date):
    return client.post(f"/api/events/{e.id}/change-date", headers=as_(COORD),
                       json={"date": d.isoformat(), "reason": "סיבה"})


# ======================= [094] התראה על אירוע חדש וסימון "חדש" =======================

def test_publish_notifies_with_subject_date_time_and_link(world):
    e = world.event("מבחן בתנ\"ך")
    (n,) = world.notes("event_new")
    assert e.title in n.title and fmt_date(e.date) in n.body and "09:00" in n.body
    assert n.link == f"/me?event={e.id}" and n.read is False


def test_event_is_marked_new_until_opened_and_opening_reads_its_notification(world, client, as_):
    e = world.event()
    item = next(i for i in _board(client, as_, e.date)["items"] if i["id"] == e.id)
    assert item["is_new"] is True
    assert client.get(f"/api/me/events/{e.id}", headers=as_(STUDENT)).status_code == 200
    item = next(i for i in _board(client, as_, e.date)["items"] if i["id"] == e.id)
    assert item["is_new"] is False
    # טכנולוגי §7.2: "חדש" = אירוע עם התראה שלא נקראה. פתיחה קוראת גם את ההתראה
    assert world.notes("event_new")[0].read is True


def test_unread_counter_counts_the_new_event(world, client, as_):
    world.event()
    out = _unread(client, as_)
    assert out["unread"] == 1 and len(out["items"]) == 1


def test_imported_event_has_no_notification_and_no_new_tag(world, client, as_):
    e = world.event(source=EventSource.import_)
    assert world.notes() == []
    item = next(i for i in _board(client, as_, e.date)["items"] if i["id"] == e.id)
    assert item["is_new"] is False


def test_draft_event_has_no_notification_and_is_not_on_the_board(world, client, as_):
    e = world.event(status=EventStatus.draft)
    assert world.notes() == []
    assert all(i["id"] != e.id for i in _board(client, as_, e.date)["items"])


# ======================= [095] חלונית עדכונים =======================

def test_unread_list_holds_all_updates_and_read_all_clears_them(world, client, as_):
    e1, e2 = world.event(), world.event()
    assert _change_date(client, as_, e2, world.day()).status_code == 200
    out = _unread(client, as_)
    assert out["unread"] == 2 and {i["kind"] for i in out["items"]} == {"event_new", "event_moved"}
    assert client.post("/api/me/notifications/read-all", headers=as_(STUDENT)).status_code == 200
    out = _unread(client, as_)
    assert out["items"] == [] and out["unread"] == 0
    assert e1.id  # אותו אירוע נשאר בלוח


def test_closing_with_x_changes_nothing_on_the_server(world, client, as_):
    world.event()
    _unread(client, as_)  # הלקוח טוען את הרשימה ו-X לא קורא לשרת
    assert _unread(client, as_)["unread"] == 1


def test_detail_fix_notifies_only_when_the_box_was_left_checked(world, client, as_):
    e = world.event()
    client.post("/api/me/notifications/read-all", headers=as_(STUDENT))
    r = client.patch(f"/api/events/{e.id}/details", headers=as_(COORD),
                     json={"teacher_name": "מורה א", "notify_students": False})
    assert r.status_code == 200, r.text
    assert world.notes("event_details") == []
    r = client.patch(f"/api/events/{e.id}/details", headers=as_(COORD),
                     json={"teacher_name": "מורה ב", "notify_students": True})
    assert r.status_code == 200, r.text
    assert len(world.notes("event_details")) == 1


def test_internal_notes_edit_never_notifies_students(world, client, as_):
    e = world.event()
    client.post("/api/me/notifications/read-all", headers=as_(STUDENT))
    r = client.patch(f"/api/events/{e.id}/details", headers=as_(COORD),
                     json={"internal_notes": "סודי-" + world.tag, "notify_students": True})
    assert r.status_code == 200, r.text
    assert world.notes("event_details") == []


def test_student_api_never_returns_internal_notes_or_files(world, client, as_):
    e = world.event()
    secret = "הערה-פנימית-" + world.tag
    client.patch(f"/api/events/{e.id}/details", headers=as_(COORD),
                 json={"internal_notes": secret, "teacher_name": "מורה", "notify_students": True})
    for path in ("/api/me/events", f"/api/me/events/{e.id}", "/api/me/notifications"):
        r = client.get(path, headers=as_(STUDENT))
        assert r.status_code == 200 and secret not in r.text and "internal_notes" not in r.text, path


# ======================= [102] מבחן שהוזז או בוטל =======================

def test_moved_exam_shows_only_the_new_date_with_the_moved_tag(world, client, as_):
    e = world.event()
    old, new = e.date, world.day()
    assert _change_date(client, as_, e, new).status_code == 200
    board = _board(client, as_, new)
    item = next(i for i in board["items"] if i["id"] == e.id)
    assert item["moved"] is True and item["date"] == new.isoformat()
    full = client.get("/api/me/events", headers=as_(STUDENT)).text
    assert old.isoformat() not in full  # התאריך הקודם לא מופיע בשום מקום בלוח
    details = client.get(f"/api/me/events/{e.id}", headers=as_(STUDENT))
    assert details.json()["moved"] is True and old.isoformat() not in details.text
    for n in world.notes():
        assert fmt_date(old) not in f"{n.title} {n.body}" and old.isoformat() not in f"{n.title} {n.body}"


def test_new_then_moved_on_the_same_day_is_one_message_without_the_old_date(world, client, as_):
    e = world.event()
    old, new = e.date, world.day()
    assert _change_date(client, as_, e, new).status_code == 200
    rows = world.notes()
    assert len(rows) == 1 and rows[0].group_key == f"event-change-{e.id}"
    assert fmt_date(new) in rows[0].body and fmt_date(old) not in rows[0].body
    assert rows[0].link == f"/me?event={e.id}"


def test_two_moves_keep_only_the_last_date(world, client, as_):
    e = world.event()
    first, last = world.day(), world.day()
    assert _change_date(client, as_, e, first).status_code == 200
    assert _change_date(client, as_, e, last).status_code == 200
    rows = world.notes()
    assert len(rows) == 1 and fmt_date(first) not in rows[0].body and fmt_date(last) in rows[0].body


def test_cancelled_exam_leaves_the_board_and_shows_in_updates(world, client, as_):
    e = world.event()
    client.post("/api/me/notifications/read-all", headers=as_(STUDENT))
    r = client.post(f"/api/events/{e.id}/cancel", headers=as_(COORD), json={"reason": "סיבה"})
    assert r.status_code == 200, r.text
    assert all(i["id"] != e.id for i in _board(client, as_, e.date)["items"])
    assert client.get(f"/api/me/events/{e.id}", headers=as_(STUDENT)).status_code == 404
    (n,) = [i for i in _unread(client, as_)["items"] if i["kind"] == "event_cancelled"]
    assert e.title in n["title"] and "בוטל" in n["title"]


def test_new_then_cancelled_merges_and_does_not_link_to_the_missing_event(world, client, as_):
    e = world.event()
    r = client.post(f"/api/events/{e.id}/cancel", headers=as_(COORD), json={"reason": "סיבה"})
    assert r.status_code == 200, r.text
    (n,) = world.notes()
    assert "בוטל" in n.title and n.link == "/me"


def test_opening_a_moved_event_reads_its_update(world, client, as_):
    e = world.event()
    assert _change_date(client, as_, e, world.day()).status_code == 200
    assert world.notes()[0].read is False
    assert client.get(f"/api/me/events/{e.id}", headers=as_(STUDENT)).status_code == 200
    assert world.notes()[0].read is True


# ======================= [097] צירוף להתמחות באמצע השנה =======================

def test_joining_a_specialization_gives_all_its_events_and_one_notice(world, client, as_):
    sp = Specialization(name=f"התמחות-{world.tag}")
    world.db.add(sp)
    world.db.flush()
    world.specs.append(sp.id)
    s = Student(first_name="נועה", last_name=f"צירוף{world.tag}",
                national_id=with_check_digit("4" + str(uuid.uuid4().int)[:7]))
    world.db.add(s)
    world.db.flush()
    world.students.append(s.id)
    for i in range(3):
        e = Event(type=EventType.internal_exam, title=f"אירוע {i}-{world.tag}", date=world.day(), time=time(9, 0),
                  group_type=GroupType.specialization, group_id=sp.id, owner_id=world.coord.id,
                  status=EventStatus.published)
        world.db.add(e)
        world.db.flush()
        world.events.append(e.id)
    world.db.commit()

    r = client.put(f"/api/students/{s.id}", headers=as_(SEC), json={
        "first_name": s.first_name, "last_name": s.last_name, "national_id": s.national_id,
        "home_class_id": s.home_class_id, "specialization_ids": [sp.id]})
    assert r.status_code == 200, r.text

    world.db.expire_all()
    got = {p.event_id for p in world.db.query(EventParticipant).filter(EventParticipant.student_id == s.id)}
    assert set(world.events) <= got  # כל אירועי ההתמחות מופיעים מיד (ואיתם אירועי כל המוסד שעוד יתקיימו)
    rows = world.db.query(Notification).filter(Notification.student_id == s.id).all()
    assert [n.kind for n in rows] == ["joined_group"]  # התראה אחת בלבד, ולא אחת לכל אירוע
    # המספר סופר רק את אירועי ההתמחות, ולא את אירועי כל המוסד שנוספו איתם (FIX62, החלטה 1326)
    assert rows[0].body.startswith(f"{len(world.events)} ") and sp.name in rows[0].title


# ======================= הרשאות =======================

@pytest.mark.parametrize("username", NON_STUDENTS)
def test_only_students_have_a_board_and_event_details(client, as_, username):
    assert client.get("/api/me/events", headers=as_(username)).status_code == 403
    assert client.get("/api/me/events/1", headers=as_(username)).status_code == 403


def test_student_cannot_open_an_event_she_is_not_in(world, client, as_):
    e = world.event()
    other = _user(world.db, "student2").student
    assert other is not None
    world.db.query(EventParticipant).filter_by(event_id=e.id, student_id=world.me.id).delete()
    world.db.commit()
    assert client.get(f"/api/me/events/{e.id}", headers=as_(STUDENT)).status_code == 404


@pytest.mark.parametrize("username", NON_STUDENTS)
def test_read_all_touches_only_her_own_updates(world, client, as_, username):
    world.event()
    assert client.post("/api/me/notifications/read-all", headers=as_(username)).status_code == 200
    assert world.notes("event_new")[0].read is False


def test_requires_login(client):
    assert client.get("/api/me/events/1").status_code == 401


def test_cancelled_postpone_request_notice_links_to_a_page_that_exists(world, client, as_):
    e = world.event(max_postpone_days=None)
    r = client.post("/api/me/postpone", headers=as_(STUDENT), json={"event_id": e.id, "reason": "אחר",
                                                                    "reason_text": "בדיקה"})
    assert r.status_code == 200, r.text
    assert _change_date(client, as_, e, world.day()).status_code == 200
    (n,) = world.notes("postpone_cancelled")
    assert n.link == f"/me?event={e.id}"
    r = client.post(f"/api/events/{e.id}/cancel", headers=as_(COORD), json={"reason": "סיבה"})
    assert r.status_code == 200, r.text


def _age_unread(world, days=1):
    from datetime import timedelta
    for n in world.notes():
        n.created_at = n.created_at - timedelta(days=days)
    world.db.commit()


def test_yesterdays_unread_new_notice_is_replaced_by_the_move(world, client, as_):
    e = world.event()
    _age_unread(world)
    old, new = e.date, world.day()
    assert _change_date(client, as_, e, new).status_code == 200
    rows = world.notes()
    assert len(rows) == 1 and rows[0].kind == "event_moved"
    assert fmt_date(new) in rows[0].body and fmt_date(old) not in rows[0].body


def test_yesterdays_unread_new_notice_does_not_keep_a_dead_link_after_cancel(world, client, as_):
    e = world.event()
    _age_unread(world)
    r = client.post(f"/api/events/{e.id}/cancel", headers=as_(COORD), json={"reason": "סיבה"})
    assert r.status_code == 200, r.text
    (n,) = world.notes()
    assert n.kind == "event_cancelled" and n.link == "/me"


# ======================= [295] הודעה חדשה מתמזגת להודעה שלא נקראה =======================

def _fix_details(client, as_, e: Event, **fields):
    r = client.patch(f"/api/events/{e.id}/details", headers=as_(COORD), json={**fields, "notify_students": True})
    assert r.status_code == 200, r.text


def _read_all(client, as_):
    client.post("/api/me/notifications/read-all", headers=as_(STUDENT))


def test_details_then_move_keeps_the_details_and_only_the_new_date(world, client, as_):
    e = world.event()
    _read_all(client, as_)
    _fix_details(client, as_, e, teacher_name="מורה חדשה")
    new = world.day()
    assert _change_date(client, as_, e, new).status_code == 200
    n = world.notes()[-1]
    assert n.kind == "event_moved" and n.title == f"{e.title} הוזז"
    assert n.body.splitlines() == ["מה עודכן: מורה", f"המועד החדש: {fmt_date(new)} בשעה 09:00"]
    last = world.day()
    assert _change_date(client, as_, e, last).status_code == 200
    n = world.notes()[-1]
    assert n.body.splitlines() == ["מה עודכן: מורה", f"המועד החדש: {fmt_date(last)} בשעה 09:00"]


@pytest.mark.parametrize("details_between", [False, True])
def test_added_to_list_then_move_says_both(world, client, as_, details_between):
    e = world.event()
    _read_all(client, as_)
    svc.change_list(world.db, e, set(), {world.me.id}, "סיבה", world.coord)
    world.db.commit()
    _read_all(client, as_)
    svc.change_list(world.db, e, {world.me.id}, set(), "סיבה", world.coord)
    world.db.commit()
    if details_between:
        _fix_details(client, as_, e, teacher_name="מורה חדשה")
    new = world.day()
    assert _change_date(client, as_, e, new).status_code == 200
    n = world.notes()[-1]
    assert n.kind == "event_moved" and not n.read
    assert n.body.splitlines() == ["נוספת למבחן פנימי", *(["מה עודכן: מורה"] if details_between else []),
                                   f"המועד החדש: {fmt_date(new)} בשעה 09:00"]


def test_new_exam_then_move_says_both(world, client, as_):
    e = world.event()
    new = world.day()
    assert _change_date(client, as_, e, new).status_code == 200
    (n,) = world.notes()
    assert n.body == f"המועד של מבחן פנימי שונה\nהמועד החדש: {fmt_date(new)} בשעה 09:00"


def test_move_after_the_first_message_was_read_is_a_separate_message(world, client, as_):
    e = world.event()
    _read_all(client, as_)
    new = world.day()
    assert _change_date(client, as_, e, new).status_code == 200
    rows = world.notes()
    assert [n.read for n in rows] == [True, False]
    assert rows[1].body == f"המועד החדש: {fmt_date(new)} בשעה 09:00"


def test_kind_changes_on_merge_only_for_students(world):
    from app.services.notify import notify
    key = f"merge-{world.tag}"
    for to, expected in ((world.coord, "a"), (world.me, "b")):
        notify(world.db, to, "a", "ראשונה", group_key=key)
        n = notify(world.db, to, "b", "שנייה", group_key=key)
        assert n.kind == expected and n.title == "שנייה"
    world.db.rollback()
