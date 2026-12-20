"""E7 (#156): סנכרון אוטומטי – שינוי שיוך לקבוצה (078) ושינוי בלוח המוסד (079), עם בדיקת התנגשויות חוזרת.

עסקי §5.1.4, §8.1, §8.3, §11 · טכנולוגי §2.3, §6 · UML F8.

הבדיקות עובדות דרך ה-API (המזכירה משנה שיוך או לוח) ודרך תור המשימות (`calendar.recompute`), ושומרות
ב-commit. לכן כל הנתונים נוצרים כאן, בקבוצות חדשות ובתאריכים רחוקים בלי נתוני דמו, ונמחקים בסוף.
"""
from __future__ import annotations

import uuid
from datetime import date, time, timedelta

import pytest

from app.clock import today
from app.models import (
    Clash, Event, EventParticipant, EventStatus, EventType, GroupType, History, JobRun, Notification,
    ParticipantOrigin, Specialization, Student, User,
)
from app.services import jobs
from app.services.util import with_check_digit

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)
WRITERS = {SEC, SUPER}


def _sunday_after(d: date) -> date:
    return d + timedelta(days=(6 - d.weekday()) % 7 or 7)


# יום ראשון רחוק (בערך עשרה חודשים קדימה): אין בו נתוני דמו, והוא עדיין בחלון של school_days
BASE = _sunday_after(today() + timedelta(days=300))


class World:
    """הנתונים של בדיקה אחת: שתי התמחויות חדשות, תלמידה, ואירועים."""

    def __init__(self, db):
        self.db = db
        self.tag = uuid.uuid4().hex[:6]
        self.events: list[int] = []
        self.students: list[int] = []
        self.specs: list[int] = []
        self.days: list[date] = []
        self.miriam = db.query(User).filter_by(username="miriam").one()
        self.chana = db.query(User).filter_by(username="chana").one()

    def spec(self, name: str) -> Specialization:
        sp = Specialization(name=f"{name}-{self.tag}")
        self.db.add(sp)
        self.db.flush()
        self.specs.append(sp.id)
        return sp

    def student(self, specs=()) -> Student:
        s = Student(first_name="נועה", last_name=f"סנכרון{self.tag}",
                    national_id=with_check_digit("3" + str(uuid.uuid4().int)[:7]))
        s.specializations = list(specs)
        self.db.add(s)
        self.db.flush()
        self.students.append(s.id)
        return s

    def event(self, title: str, d: date, group: Specialization | None, owner: User, *, kind=EventType.internal_exam,
              status=EventStatus.published, before=0, after=0, students=(), excluded=(), manual=()) -> Event:
        e = Event(type=kind, title=f"{title}-{self.tag}", date=d, time=time(9, 0),
                  fixed=kind == EventType.external_exam,  # מבחן חיצוני תמיד קבוע (CHECK במסד)
                  group_type=GroupType.specialization if group else GroupType.institution,
                  group_id=group.id if group else None, owner_id=owner.id,
                  status=EventStatus.published if status == EventStatus.cancelled else status,
                  blocked_before=before, blocked_after=after)
        for s in students:
            e.participants.append(EventParticipant(student_id=s.id, origin=ParticipantOrigin.group))
        for s in excluded:
            e.participants.append(EventParticipant(student_id=s.id, origin=ParticipantOrigin.group,
                                                   manually_excluded=True))
        for s in manual:
            e.participants.append(EventParticipant(student_id=s.id, origin=ParticipantOrigin.manual))
        self.db.add(e)
        self.db.flush()
        if status == EventStatus.cancelled:  # מצב התחלתי לא חוקי במכונת המצבים – מציבות ישירות לבדיקה
            self.db.query(Event).filter_by(id=e.id).update({"status": status})
            self.db.expire(e)
        self.events.append(e.id)
        return e

    def participants(self, e: Event) -> dict[int, EventParticipant]:
        self.db.expire_all()
        return {p.student_id: p for p in self.db.query(EventParticipant).filter_by(event_id=e.id)}

    def notes(self, kind: str, user: User | None = None) -> list[Notification]:
        self.db.expire_all()
        q = self.db.query(Notification).filter(Notification.kind == kind,
                                               (Notification.title.contains(self.tag)) |
                                               (Notification.body.contains(self.tag)))
        if user is not None:
            q = q.filter(Notification.user_id == user.id)
        return q.all()

    def cleanup(self, client, as_):
        db = self.db
        db.rollback()
        for d in self.days:
            client.delete(f"/api/calendar/period?start={d}&end={d}", headers=as_(SEC))
        jobs.run_queued()
        db.expire_all()
        db.query(Notification).filter(Notification.title.contains(self.tag) |
                                      Notification.body.contains(self.tag)).delete(synchronize_session=False)
        if self.students:
            db.query(Notification).filter(Notification.student_id.in_(self.students)).delete(synchronize_session=False)
        if self.events:
            db.query(Clash).filter(Clash.event_id.in_(self.events) | Clash.existing_event_id.in_(self.events)).delete(
                synchronize_session=False)
            db.query(History).filter(History.entity_type == "event", History.entity_id.in_(self.events)).delete(
                synchronize_session=False)
            db.query(EventParticipant).filter(EventParticipant.event_id.in_(self.events)).delete(
                synchronize_session=False)
            db.query(Event).filter(Event.id.in_(self.events)).delete(synchronize_session=False)
        for sid in self.students:
            db.query(EventParticipant).filter_by(student_id=sid).delete()
            db.query(History).filter_by(entity_type="student", entity_id=sid).delete()
            s = db.get(Student, sid)
            if s is not None:
                s.specializations = []
                db.flush()
                db.delete(s)
        db.flush()
        for spid in self.specs:
            sp = db.get(Specialization, spid)
            if sp is not None:
                db.delete(sp)
        db.commit()


@pytest.fixture()
def world(db, client, as_):
    w = World(db)
    yield w
    w.cleanup(client, as_)


def _assign(client, as_, s: Student, specs, who=SEC):
    return client.put(f"/api/students/{s.id}", headers=as_(who), json={
        "first_name": s.first_name, "last_name": s.last_name, "national_id": s.national_id,
        "home_class_id": s.home_class_id, "specialization_ids": [sp.id for sp in specs]})


# ====================== 078: הצטרפות לקבוצה ועזיבה ======================

def test_joining_adds_her_only_to_future_events_of_the_group(client, as_, world):
    x = world.spec("הצטרפות")
    s = world.student()
    past = world.event("עבר", today() - timedelta(days=3), x, world.miriam)
    future = world.event("עתיד", BASE, x, world.miriam)
    draft = world.event("טיוטה", BASE + timedelta(days=2), x, world.miriam, status=EventStatus.draft)
    cancelled = world.event("בוטל", BASE + timedelta(days=3), x, world.miriam, status=EventStatus.cancelled)
    world.db.commit()

    r = _assign(client, as_, s, [x])
    assert r.status_code == 200, r.text

    assert s.id in world.participants(future)
    assert world.participants(future)[s.id].origin == ParticipantOrigin.group
    assert s.id in world.participants(draft)
    assert s.id not in world.participants(past)
    assert s.id not in world.participants(cancelled)


def test_manual_exclusion_is_kept_when_she_joins(client, as_, world):
    x = world.spec("הוצאה")
    s = world.student()
    excluded_from = world.event("הוצאה-ידנית", BASE, x, world.miriam, excluded=[s])
    world.db.commit()

    assert _assign(client, as_, s, [x]).status_code == 200

    row = world.participants(excluded_from)[s.id]
    assert row.manually_excluded is True


def test_owner_gets_a_digest_note_when_a_student_is_added(client, as_, world):
    x = world.spec("הודעה")
    s = world.student()
    world.event("מבחן", BASE, x, world.miriam)
    world.db.commit()

    assert _assign(client, as_, s, [x]).status_code == 200

    notes = world.notes("student_joined", world.miriam)
    assert len(notes) == 1
    assert notes[0].delivery.value == "digest"


def test_clash_created_by_joining_is_recorded_and_both_coordinators_told(client, as_, world):
    """תלמידה בהתמחות Y (מבחן של חנה ביום ראשון) מצטרפת ל-X (מבחן של מרים באותו יום): התנגשות."""
    x, y = world.spec("X"), world.spec("Y")
    s = world.student([y])
    other = world.event("מבחן-Y", BASE, y, world.chana, students=[s])
    joined = world.event("מבחן-X", BASE, x, world.miriam)
    world.db.commit()

    assert _assign(client, as_, s, [x, y]).status_code == 200

    world.db.expire_all()
    clashes = world.db.query(Clash).filter(Clash.source == "join", Clash.event_id == joined.id).all()
    assert [(c.existing_event_id, c.subkind, c.student_ids) for c in clashes] == [(other.id, "same_day", [s.id])]
    assert len(world.notes("join_clash", world.miriam)) == 1
    assert len(world.notes("join_clash", world.chana)) == 1


def test_clash_between_two_events_of_the_joined_group_is_not_new(client, as_, world):
    """שני מבחנים של אותה קבוצה באותו יום כבר התנגשו לכל הקבוצה; הצטרפות לא יוצרת התנגשות חדשה."""
    x = world.spec("זוג")
    s = world.student()
    world.event("ראשון", BASE, x, world.miriam)
    world.event("שני", BASE, x, world.miriam)
    world.db.commit()

    assert _assign(client, as_, s, [x]).status_code == 200

    assert world.notes("join_clash") == []


def _impact(client, as_, s: Student, specs):
    r = client.post(f"/api/students/impact?student_id={s.id}", headers=as_(SEC), json={
        "first_name": s.first_name, "last_name": s.last_name, "national_id": s.national_id,
        "home_class_id": s.home_class_id, "specialization_ids": [sp.id for sp in specs]})
    assert r.status_code == 200, r.text
    return r.json()


def test_impact_preview_reports_the_clash_that_saving_creates(client, as_, world):
    """תצוגת ההשפעה מראה למזכירה את ההתנגשות שתיווצר בשמירה, בלי לכתוב כלום (FIX60, החלטה 1301)."""
    x, y = world.spec("X"), world.spec("Y")
    s = world.student([y])
    other = world.event("מבחן-Y", BASE, y, world.chana, students=[s])
    joined = world.event("מבחן-X", BASE, x, world.miriam)
    world.db.commit()

    impact = _impact(client, as_, s, [x, y])
    assert impact["events_added"] >= 1
    assert [(c["event_id"], c["existing_event_id"], c["subkind"]) for c in impact["clashes"]] == \
        [(joined.id, other.id, "same_day")]
    # התצוגה לא כותבת: אין התנגשות, התלמידה לא נכנסה לאירוע ואין התראות
    world.db.expire_all()
    assert world.db.query(Clash).filter(Clash.event_id == joined.id).count() == 0
    assert s.id not in world.participants(joined)
    assert world.notes("join_clash") == []

    assert _assign(client, as_, s, [x, y]).status_code == 200
    world.db.expire_all()
    assert world.db.query(Clash).filter(Clash.source == "join", Clash.event_id == joined.id).count() == 1


def test_impact_preview_matches_the_listener(client, as_, world):
    """אותו חישוב כמו בשמירה: זוג מאותה קבוצה לא נחשב, ואירוע שהיא עוזבת לא מתנגש."""
    x, y, z = world.spec("זוג"), world.spec("עוזבת"), world.spec("חדשה")
    s = world.student([y])
    world.event("ראשון", BASE, x, world.miriam)
    world.event("שני", BASE, x, world.miriam)
    world.event("נעזב", BASE + timedelta(days=7), y, world.chana, students=[s])
    world.event("במקומו", BASE + timedelta(days=7), z, world.miriam)
    world.db.commit()

    impact = _impact(client, as_, s, [x, z])
    assert impact["events_added"] >= 3 and impact["events_removed"] == 1  # ועוד אירועי "כל המוסד" מהדמו
    assert impact["clashes"] == []


def test_leaving_removes_her_from_future_events_and_keeps_history(client, as_, world):
    y = world.spec("עזיבה")
    s = world.student([y])
    past = world.event("עבר", today() - timedelta(days=3), y, world.chana, students=[s])
    future = world.event("עתיד", BASE, y, world.chana, students=[s])
    added_by_hand = world.event("ידני", BASE + timedelta(days=1), y, world.chana, manual=[s])
    world.db.commit()

    assert _assign(client, as_, s, []).status_code == 200

    assert s.id not in world.participants(future)
    assert s.id in world.participants(past)
    assert s.id in world.participants(added_by_hand)


def test_new_student_joins_future_institution_events(client, as_, world):
    x = world.spec("מוסד")
    inst = world.event("כל-המוסד", BASE, None, world.miriam, kind=EventType.activity)
    world.db.commit()
    r = client.post("/api/students", headers=as_(SEC), json={
        "first_name": "נועה", "last_name": f"סנכרון{world.tag}",
        "national_id": with_check_digit("3" + str(uuid.uuid4().int)[:7]), "specialization_ids": [x.id]})
    assert r.status_code == 200, r.text
    world.students.append(r.json()["id"])

    assert r.json()["id"] in world.participants(inst)


@pytest.mark.parametrize("who", ALL)
def test_only_secretaries_change_membership_and_trigger_sync(client, as_, world, who):
    x = world.spec("הרשאה")
    s = world.student()
    future = world.event("עתיד", BASE, x, world.miriam)
    world.db.commit()

    r = _assign(client, as_, s, [x], who=who)

    assert r.status_code == (200 if who in WRITERS else 403)
    assert (s.id in world.participants(future)) == (who in WRITERS)


# ====================== 079: שינוי בלוח המוסד ======================

def _holiday(client, as_, world, d: date, who=SEC):
    world.days.append(d)
    return client.post("/api/calendar", headers=as_(who),
                       json={"start": d.isoformat(), "type": "holiday", "name": f"חג-{world.tag}"})


def _recompute_runs() -> list[JobRun]:
    return [r for r in jobs.run_queued() if r.name == "calendar.recompute"]


@pytest.fixture()
def calendar_case(world):
    """A: מבחן ביום ראשון שחוסם 2 ימי לימודים אחריו. B: מבחן ביום רביעי (3 ימי לימודים אחריו, בלי התנגשות).
    חג ביום שני מקרב את B ל-2 ימי לימודים – התנגשות חדשה. D: מבחן חיצוני ביום שני עצמו (חיצוני לא זז
    אוטומטית, ולכן נשאר על החג ומסומן – החלטה 550). C: מבחן רחוק."""
    x, y = world.spec("לוח-X"), world.spec("לוח-Y")
    s = world.student([x, y])
    case = {
        "s": s,
        "A": world.event("A", BASE, x, world.miriam, after=2, students=[s]),
        "B": world.event("B", BASE + timedelta(days=3), y, world.chana, students=[s]),
        "D": world.event("D", BASE + timedelta(days=1), x, world.miriam, kind=EventType.external_exam, students=[s]),
        "C": world.event("C", BASE + timedelta(days=28), x, world.miriam, before=1, students=[s]),
    }
    world.db.commit()
    return case


def test_event_that_falls_on_a_new_holiday_is_marked_and_owner_told(client, as_, world, calendar_case):
    d = calendar_case["D"]
    assert _holiday(client, as_, world, d.date).status_code == 200

    world.db.expire_all()
    assert world.db.get(Event, d.id).needs_attention == f"האירוע נופל על חג-{world.tag}"
    assert len(world.notes("calendar_holiday", world.miriam)) == 1


def test_removing_the_holiday_clears_the_mark(client, as_, world, calendar_case):
    d = calendar_case["D"]
    _holiday(client, as_, world, d.date)
    r = client.delete(f"/api/calendar/period?start={d.date}&end={d.date}", headers=as_(SEC))
    assert r.status_code == 200

    world.db.expire_all()
    assert world.db.get(Event, d.id).needs_attention is None


def test_recheck_runs_as_background_job_and_only_on_affected_events(client, as_, world, calendar_case):
    _holiday(client, as_, world, calendar_case["D"].date)
    world.db.expire_all()
    # ההתנגשות עוד לא חושבה בבקשה עצמה – היא במשימת הרקע
    assert world.db.query(Clash).filter(Clash.event_id.in_(world.events), Clash.source == "calendar").count() == 0

    runs = _recompute_runs()

    assert [r.status for r in runs] == ["ok"]
    # A (החסימה שלו מכסה את החג) ו-D (על החג). B בלי חסימה, C רחוק – לא נבדקים
    assert runs[0].result["checked"] == 2


def test_new_clash_from_calendar_change_notifies_affected_coordinators(client, as_, world, calendar_case):
    a, b = calendar_case["A"], calendar_case["B"]
    _holiday(client, as_, world, calendar_case["D"].date)
    _recompute_runs()

    world.db.expire_all()
    rows = world.db.query(Clash).filter(Clash.source == "calendar", Clash.event_id.in_(world.events)).all()
    assert [({c.event_id, c.existing_event_id}, c.student_ids) for c in rows] == [({a.id, b.id}, [calendar_case["s"].id])]
    # A–D כבר התנגשו לפני השינוי: לא נרשמת התנגשות חדשה ולא נשלחת הודעה עליה
    for who in (world.miriam, world.chana):
        notes = world.notes("calendar_clash", who)
        assert len(notes) == 1, who.username
        assert notes[0].delivery.value == "digest"  # במערכת (פעמון) וגם בסיכום היומי


def test_recheck_is_idempotent(client, as_, world, calendar_case):
    _holiday(client, as_, world, calendar_case["D"].date)
    run = _recompute_runs()[0]
    again = jobs.run_job("calendar.recompute", payload=run.payload)
    assert again.status == "ok"
    world.db.expire_all()
    assert world.db.query(Clash).filter(Clash.source == "calendar", Clash.event_id.in_(world.events)).count() == 1


@pytest.mark.parametrize("who", ALL)
def test_only_secretaries_change_the_calendar_and_trigger_recheck(client, as_, world, calendar_case, who):
    d = calendar_case["D"]
    r = _holiday(client, as_, world, d.date, who=who)
    assert r.status_code == (200 if who in WRITERS else 403)
    world.db.expire_all()
    assert (world.db.get(Event, d.id).needs_attention is not None) == (who in WRITERS)
    assert bool(_recompute_runs()) == (who in WRITERS)


@pytest.mark.parametrize("who", ALL)
def test_keep_a_calendar_clash_only_by_an_involved_coordinator(client, as_, world, calendar_case, who):
    """"השאר כך" על התנגשות מהסנכרון: רק מרכזת שאחד האירועים שלה (מרים או חנה). אחרות 403."""
    _holiday(client, as_, world, calendar_case["D"].date)
    _recompute_runs()
    world.db.expire_all()
    c = world.db.query(Clash).filter(Clash.source == "calendar", Clash.event_id.in_(world.events)).one()
    r = client.post(f"/api/clashes/{c.id}/keep", headers=as_(who))
    assert r.status_code == (200 if who == COORD else 403)


# ====================== חג שנוסף: מבחן פנימי זז אוטומטית (עדכון 19.12, החלטות 550–554) ======================

MONDAY, TUESDAY, WEDNESDAY = BASE + timedelta(days=1), BASE + timedelta(days=2), BASE + timedelta(days=3)


@pytest.fixture()
def holiday_case(world):
    """מבחן פנימי שפורסם ביום שני, לתלמידה אחת, בהתמחות חדשה."""
    x = world.spec("חג-X")
    s = world.student([x])
    case = {"s": s, "x": x, "E": world.event("E", MONDAY, x, world.miriam, students=[s])}
    world.db.commit()
    return case


def _history(world, e: Event) -> list[History]:
    world.db.expire_all()
    return world.db.query(History).filter_by(entity_type="event", entity_id=e.id).order_by(History.id).all()


def test_internal_exam_on_new_holiday_moves_to_next_free_school_day(client, as_, world, holiday_case):
    e = holiday_case["E"]
    assert _holiday(client, as_, world, MONDAY).status_code == 200

    world.db.expire_all()
    moved = world.db.get(Event, e.id)
    assert moved.date == TUESDAY
    assert moved.moved is True
    assert moved.needs_attention is None
    h = _history(world, e)[-1]
    assert h.action == "שינוי תאריך"
    assert h.old_value == {"date": MONDAY.isoformat()} and h.new_value == {"date": TUESDAY.isoformat()}
    assert "הזזה אוטומטית" in h.reason


def test_coordinator_gets_an_email_and_students_are_told(client, as_, world, holiday_case):
    s = holiday_case["s"]
    _holiday(client, as_, world, MONDAY)

    notes = world.notes("calendar_auto_moved", world.miriam)
    assert len(notes) == 1
    assert notes[0].delivery.value == "immediate"  # מייל מיד, לא רק בסיכום
    assert world.notes("calendar_holiday", world.miriam) == []  # לא גם "יש לקבוע מועד אחר"
    world.db.expire_all()
    assert world.db.query(Notification).filter_by(student_id=s.id, kind="event_moved").count() == 1


def test_auto_move_skips_a_day_with_a_clash(client, as_, world, holiday_case):
    s = holiday_case["s"]
    other = world.event("אחר", TUESDAY, world.spec("חג-Y"), world.chana, students=[s])
    world.db.commit()
    _holiday(client, as_, world, MONDAY)

    world.db.expire_all()
    assert world.db.get(Event, holiday_case["E"].id).date == WEDNESDAY
    assert world.db.get(Event, other.id).date == TUESDAY  # המבחן האחר לא זז


def test_two_exams_on_the_holiday_do_not_move_to_the_same_day(client, as_, world, holiday_case):
    s = holiday_case["s"]
    second = world.event("שני", MONDAY, world.spec("חג-Z"), world.chana, students=[s])
    world.db.commit()
    _holiday(client, as_, world, MONDAY)

    world.db.expire_all()
    days = {world.db.get(Event, holiday_case["E"].id).date, world.db.get(Event, second.id).date}
    assert days == {TUESDAY, WEDNESDAY}


def test_moves_even_when_not_postponable(client, as_, world, holiday_case):
    e = holiday_case["E"]
    world.db.query(Event).filter_by(id=e.id).update({"postponable": False, "max_postpone_days": None})
    world.db.commit()
    _holiday(client, as_, world, MONDAY)

    world.db.expire_all()
    assert world.db.get(Event, e.id).date == TUESDAY  # חג = כוח עליון (החלטה 551)


@pytest.mark.parametrize("kind,status", [
    (EventType.external_exam, EventStatus.published),  # התאריך של הגוף החיצוני
    (EventType.internal_exam, EventStatus.draft),  # מועד לא סופי
    (EventType.internal_exam, EventStatus.pending_approval),  # בקשה ממתינה על התאריך הזה
    (EventType.trip, EventStatus.published),  # לא מבחן
])
def test_other_events_on_the_holiday_are_marked_not_moved(client, as_, world, kind, status):
    x = world.spec("חג-M")
    s = world.student([x])
    e = world.event("M", MONDAY, x, world.miriam, kind=kind, status=status, students=[s])
    world.db.commit()
    _holiday(client, as_, world, MONDAY)

    world.db.expire_all()
    got = world.db.get(Event, e.id)
    assert got.date == MONDAY
    assert got.needs_attention == f"האירוע נופל על חג-{world.tag}"
    assert len(world.notes("calendar_holiday", world.miriam)) == 1
    assert world.notes("calendar_auto_moved", world.miriam) == []


def test_no_free_day_in_window_marks_and_sends_urgent_email(client, as_, world, holiday_case, monkeypatch):
    from app.services import app_settings
    real = app_settings.get
    monkeypatch.setattr(app_settings, "get",
                        lambda key, db=None: 1 if key == "alternatives.window_school_days" else real(key, db))
    s = holiday_case["s"]
    world.event("חוסם", TUESDAY, world.spec("חג-B"), world.chana, students=[s])  # היום היחיד בחלון תפוס
    world.db.commit()
    _holiday(client, as_, world, MONDAY)

    world.db.expire_all()
    e = world.db.get(Event, holiday_case["E"].id)
    assert e.date == MONDAY
    assert e.needs_attention == f"האירוע נופל על חג-{world.tag}"
    notes = world.notes("calendar_holiday", world.miriam)
    assert len(notes) == 1 and notes[0].urgent and notes[0].delivery.value == "immediate"
    assert "לא נמצא יום פנוי" in notes[0].body


def test_removing_the_holiday_does_not_move_the_exam_back(client, as_, world, holiday_case):
    _holiday(client, as_, world, MONDAY)
    r = client.delete(f"/api/calendar/period?start={MONDAY}&end={MONDAY}", headers=as_(SEC))
    assert r.status_code == 200

    world.db.expire_all()
    assert world.db.get(Event, holiday_case["E"].id).date == TUESDAY  # החלטה 554


@pytest.mark.parametrize("who", ALL)
def test_only_secretaries_trigger_the_auto_move(client, as_, world, holiday_case, who):
    r = _holiday(client, as_, world, MONDAY, who=who)
    assert r.status_code == (200 if who in WRITERS else 403)
    world.db.expire_all()
    assert (world.db.get(Event, holiday_case["E"].id).date == TUESDAY) == (who in WRITERS)
