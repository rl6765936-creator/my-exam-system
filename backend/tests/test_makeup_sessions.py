"""מועדי השלמה אצל המזכירות (M2, #147): יצירה ופרסום, שינוי, ביטול, הערות וטופסי מבחן.

עסקי §7.1.1, §7.1.5; טכנולוגי §4.6, §6, §10.2; החלטות 250–258.
"""
import itertools
from datetime import datetime, time

import pytest

from app.clock import frozen, today
from app.models import (
    Debt, DebtReason, DebtStatus, Event, EventStatus, EventType, History, MakeupForm,
    MakeupRequest, MakeupSlot, MRStatus, Notification, SlotStatus, Student, Subject, User,
)
from app.services import jobs
from app.services import makeup as mk
from app.services import makeup_placement as placement
from app.services import makeup_sessions as ms
from app.services.notify import coordinators, secretaries
from app.services.school_calendar import SchoolDays

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"

# כל בדיקה מקבלת תאריך משלה (ימי לימודים רחוקים), כדי שמבחנים של אותה תלמידה ביום לא יתערבבו בין בדיקות
_offsets = itertools.count(60, 3)


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _day(db, offset=None):
    return SchoolDays(db).add(today(), offset if offset is not None else next(_offsets))


def _subject_of(db, username) -> Subject:
    return db.query(Subject).filter_by(coordinator_id=_user(db, username).id).order_by(Subject.id).first()


def _fresh_duty(db, subject: Subject | None = None, exclude_students=()) -> Debt:
    """חובה חדשה (נעדרה) לתלמידה ולמבחן עבר שעוד אין להם חובה."""
    taken = {(d.student_id, d.event_id) for d in db.query(Debt).all()}
    q = db.query(Event).filter(Event.status == EventStatus.published, Event.subject_id.isnot(None),
                               Event.type == EventType.internal_exam, Event.date < today())
    if subject is not None:
        q = q.filter(Event.subject_id == subject.id)
    for e in q.order_by(Event.id):
        for p in e.participants:
            if (p.student_id, e.id) not in taken and p.student_id not in exclude_students:
                d = mk.create_debt(db, db.get(Student, p.student_id), e, DebtReason.absent, _user(db, SEC))
                db.flush()
                return d
    # נגמרו הצירופים בנתוני הדמו: מבחן עבר חדש באותו מקצוע, עם אותן משתתפות
    from sqlalchemy import inspect as sa_inspect
    from app.models import EventParticipant
    e0 = q.order_by(Event.id).first()
    assert e0 is not None, "אין מבחן עבר במקצוע"
    cols = {c.key: getattr(e0, c.key) for c in sa_inspect(Event).column_attrs if c.key not in ("id", "created_at")}
    e = Event(**{**cols, "title": f"{e0.title} (בדיקה {next(_offsets)})"})
    db.add(e)
    db.flush()
    for p in e0.participants:
        db.add(EventParticipant(event_id=e.id, student_id=p.student_id))
    db.flush()
    db.refresh(e)
    p = next(p for p in e.participants if p.student_id not in exclude_students)
    d = mk.create_debt(db, db.get(Student, p.student_id), e, DebtReason.absent, _user(db, SEC))
    db.flush()
    return d


def _placed(db, s: MakeupSlot, subject=None, approve=True) -> MakeupRequest:
    """M4: בקשה עם יום וסיבה. approve=True – המרכזת אישרה (שובצה); False – ממתינה לאישור המרכזת."""
    d = _fresh_duty(db, subject or s.subjects[0])
    mr = placement.request_makeup(db, d, s, "מחלה", None, _user(db, SEC))
    if approve:
        # בקשה שלא אושרה פגה יום לימודים לפני ההשלמה (FIX54): המרכזת אישרה ביום הלימודים הקודם
        with frozen(datetime.combine(SchoolDays(db).add(today(), -1), time(8))):
            placement.decide(db, [mr], mk.subject_coordinator(db, d), True, None)
    return mr


def _session(db, subjects=None, offset=None) -> MakeupSlot:
    subjects = subjects or [_subject_of(db, COORD)]
    s = ms.create_session(db, _day(db, offset), time(14, 30), [x.id for x in subjects], [], _user(db, SEC))
    db.commit()
    return s


def _notes(db, kind, ref_id=None, **flt):
    q = db.query(Notification).filter(Notification.kind == kind)
    if ref_id is not None:
        q = q.filter(Notification.ref_id == ref_id)
    return q.filter_by(**flt).all()


def _body(db, **over):
    b = {"date": _day(db).isoformat(), "time": "14:30", "subject_ids": [_subject_of(db, COORD).id], "event_ids": []}
    b.update(over)
    return b


# ---------------- יצירה ופרסום (026) ----------------

def test_secretary_creates_and_publishes_immediately(client, as_, db):
    r = client.post("/api/makeup-sessions", headers=as_(SEC), json=_body(db))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "published" and out["status_label"]  # בלי שלב אישור (עסקי §7.1.1 #2)
    s = db.get(MakeupSlot, out["id"])
    assert s.status == SlotStatus.published
    h = db.query(History).filter_by(entity_type="slot", entity_id=s.id).all()
    assert any(x.action == "מועד השלמה פורסם" for x in h)


def test_all_coordinators_get_notified_on_publish(client, as_, db):
    sid = client.post("/api/makeup-sessions", headers=as_(SEC), json=_body(db)).json()["id"]
    got = {n.user_id for n in _notes(db, "session_published", sid)}
    assert got == {c.id for c in coordinators(db)}
    assert all(n.link == f"/slots/{sid}" for n in _notes(db, "session_published", sid))


def test_create_by_original_exams(client, as_, db):
    exam = _fresh_duty(db).event
    db.commit()
    r = client.post("/api/makeup-sessions", headers=as_(SEC), json=_body(db, subject_ids=[], event_ids=[exam.id]))
    assert r.status_code == 200, r.text
    assert [e["id"] for e in r.json()["events"]] == [exam.id]


@pytest.mark.parametrize("over,msg", [
    ({"subject_ids": [], "event_ids": []}, "יש לבחור מקצועות או מבחנים"),
    ({"subject_ids": [999999]}, "מקצוע לא נמצא"),
    ({"subject_ids": [], "event_ids": [999999]}, "מבחן לא נמצא"),
])
def test_create_validation(client, as_, db, over, msg):
    r = client.post("/api/makeup-sessions", headers=as_(SEC), json=_body(db, **over))
    assert r.status_code == 400 and r.json()["message_he"] == msg


def test_create_in_the_past_is_rejected(client, as_, db):
    r = client.post("/api/makeup-sessions", headers=as_(SEC), json=_body(db, date="2020-01-01"))
    assert r.status_code == 400


def test_non_exam_event_is_rejected(client, as_, db):
    act = db.query(Event).filter(Event.type == EventType.activity).first()
    r = client.post("/api/makeup-sessions", headers=as_(SEC), json=_body(db, subject_ids=[], event_ids=[act.id]))
    assert r.status_code == 400


def test_no_capacity_limit(db):
    """אין הגבלת מקומות (עסקי §7.1.1 #1): כמה נבחנות שרוצות באותו מועד."""
    s = _session(db)
    for _ in range(3):
        _placed(db, s)
    db.commit()
    assert len(mk.slot_examinees(db, s)) == 3


# ---------------- רשימה עם סינון ----------------

def test_list_filters(client, as_, db):
    mine = _subject_of(db, COORD)
    other = _subject_of(db, "chana") or db.query(Subject).filter(Subject.id != mine.id).first()
    a = _session(db, [mine])
    b = _session(db, [other])
    c = _session(db, [mine])
    ms.cancel_session(db, c, "בדיקה", _user(db, SEC))
    db.commit()

    def ids(**params):
        r = client.get("/api/makeup-sessions", headers=as_(SEC), params=params)
        assert r.status_code == 200, r.text
        return {x["id"] for x in r.json()}

    assert {a.id, b.id} <= ids() and c.id not in ids()
    assert c.id in ids(status="cancelled") and a.id not in ids(status="cancelled")
    assert {a.id, b.id, c.id} <= ids(status="all")
    assert a.id in ids(subject_id=mine.id) and b.id not in ids(subject_id=mine.id)
    assert ids(date_from=a.date.isoformat(), date_to=a.date.isoformat()) >= {a.id}
    assert b.id not in ids(date_from=a.date.isoformat(), date_to=a.date.isoformat())


def test_past_filter_shows_held_sessions(client, as_, db):
    r = client.get("/api/makeup-sessions", headers=as_(SEC), params={"status": "past"})
    assert r.status_code == 200
    assert any(x["status"] == "held" for x in r.json())  # מועד הדמו שעבר


# ---------------- הערות ----------------

def test_coordinator_comments_and_secretaries_notified(client, as_, db):
    s = _session(db)
    r = client.post(f"/api/makeup-sessions/{s.id}/comments", headers=as_(KODESH), json={"text": "צריך חדר שקט"})
    assert r.status_code == 200, r.text
    assert [c["text"] for c in r.json()["comments"]] == ["צריך חדר שקט"]
    got = {n.user_id for n in _notes(db, "session_comment", s.id)}
    assert got == {u.id for u in secretaries(db)}


def test_empty_comment_is_rejected(client, as_, db):
    s = _session(db)
    assert client.post(f"/api/makeup-sessions/{s.id}/comments", headers=as_(COORD), json={"text": "  "}).status_code == 400


# ---------------- שינוי (027) ----------------

def test_change_requires_reason(client, as_, db):
    s = _session(db)
    r = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC), json=_body(db, reason=" "))
    assert r.status_code == 400 and r.json()["message_he"] == "נימוק הוא שדה חובה"


def test_change_date_notifies_examinees_and_coordinators_and_is_recorded(client, as_, db):
    s = _session(db)
    placed = _placed(db, s)
    waiting = _placed(db, s, approve=False)
    db.commit()
    new_day = _day(db)
    r = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC),
                     json=_body(db, date=new_day.isoformat(), time="09:00", reason="חופשה"))
    assert r.status_code == 200, r.text
    db.expire_all()
    s = db.get(MakeupSlot, s.id)
    assert s.status == SlotStatus.changed and s.date == new_day and s.reason == "חופשה"
    # השיבוצים נשארים (החלטה 252)
    assert db.get(MakeupRequest, placed.id).status == MRStatus.placed
    students = {n.student_id for n in _notes(db, "session_changed") if n.student_id}
    assert placed.debt.student_id in students
    # בקשה ממתינה: נשארת ממתינה בלי יום, והתלמידה מתבקשת לבחור יום אחר (החלטות 319, 971)
    w = db.get(MakeupRequest, waiting.id)
    assert w.status == MRStatus.awaiting_eligibility and w.slot_id is None
    assert waiting.debt.student_id not in students
    assert any(n.student_id == waiting.debt.student_id and "לבחור יום אחר" in (n.body or "")
               for n in _notes(db, "session_cancelled"))
    assert {n.user_id for n in _notes(db, "session_changed", s.id)} >= {c.id for c in coordinators(db)}
    h = db.query(History).filter_by(entity_type="slot", entity_id=s.id, action="שינוי מועד השלמה").one()
    assert h.reason == "חופשה" and h.old_value["time"] == "14:30" and h.new_value["time"] == "09:00"


def test_time_only_change_keeps_pending_on_the_day(client, as_, db):
    """שינוי שעה בלבד: הבקשה הממתינה נשארת על אותו יום ומקבלת הודעה על השעה החדשה (החלטה 971)."""
    s = _session(db)
    waiting = _placed(db, s, approve=False)
    db.commit()
    r = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC),
                     json=_body(db, date=s.date.isoformat(), time="10:00", reason="שעה"))
    assert r.status_code == 200, r.text
    db.expire_all()
    w = db.get(MakeupRequest, waiting.id)
    assert w.status == MRStatus.awaiting_eligibility and w.slot_id == s.id
    assert any(n.student_id == waiting.debt.student_id for n in _notes(db, "session_changed"))
    assert not any(n.student_id == waiting.debt.student_id for n in _notes(db, "session_cancelled"))


def test_second_change_keeps_status_changed(client, as_, db):
    """"שונה" על מועד שכבר שונה אינו מעבר נוסף, אבל השינוי עצמו נרשם."""
    s = _session(db)
    for t in ("10:00", "11:00"):
        r = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC),
                         json=_body(db, date=s.date.isoformat(), time=t, reason="שעה"))
        assert r.status_code == 200, r.text
    assert db.query(History).filter_by(entity_type="slot", entity_id=s.id, action="שינוי מועד השלמה").count() == 2


def test_change_without_any_difference_is_rejected(client, as_, db):
    s = _session(db)
    r = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC),
                     json=_body(db, date=s.date.isoformat(), reason="כלום"))
    assert r.status_code == 400


def test_change_moves_voice_call(db):
    s = _session(db)
    mr = _placed(db, s)
    db.commit()
    from app.models import VoiceCallItem
    before = {i.id for i in db.query(VoiceCallItem).filter_by(request_id=mr.id, cancelled=False)}
    new_day = _day(db)
    ms.change_session(db, s, new_day, s.time, [x.id for x in s.subjects], [], "שינוי", _user(db, SEC))
    db.commit()
    after = db.query(VoiceCallItem).filter_by(request_id=mr.id, cancelled=False).all()
    if before:  # צינתוק דלוק כברירת מחדל (voice.enabled_by_default)
        # הפריט הישן בוטל ונוצר פריט ליום החדש. השיחה יכולה להיות שיחה קיימת של התלמידה, שיוצאת מוקדם יותר
        # (צינתוק אחד לתלמידה, החלטה 1101) – אבל תמיד לפני היום החדש
        assert after and not before & {i.id for i in after}
        assert max(i.call.send_date for i in after) < new_day


def test_removing_subject_releases_its_examinees(client, as_, db):
    mine, other = _subject_of(db, COORD), _subject_of(db, KODESH)
    s = _session(db, [mine, other])
    keep = _placed(db, s, mine)
    gone = _placed(db, s, other)
    db.commit()
    body = _body(db, date=s.date.isoformat(), subject_ids=[mine.id], reason="רק מקצוע אחד")
    p = client.post(f"/api/makeup-sessions/{s.id}/preview", headers=as_(SEC), json=body)
    assert p.status_code == 200, p.text
    # (ייתכנו גם נבחנות ששובצו אוטומטית כשהמועד פורסם – "לא עברה", M4)
    released = [x["request_id"] for x in p.json()["released"]]
    assert gone.id in released and keep.id not in released
    assert db.get(MakeupRequest, gone.id).status == MRStatus.placed  # התצוגה לא שומרת
    r = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC), json=body)
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(MakeupRequest, keep.id).status == MRStatus.placed
    g = db.get(MakeupRequest, gone.id)
    assert g.status == MRStatus.awaiting_session_choice and g.slot_id is None


def test_preview_lists_who_will_be_notified_and_over_limit(client, as_, db):
    s = _session(db)
    mr = _placed(db, s)
    db.commit()
    p = client.post(f"/api/makeup-sessions/{s.id}/preview", headers=as_(SEC),
                    json=_body(db, date=_day(db).isoformat()))
    assert p.status_code == 200
    assert [x["request_id"] for x in p.json()["notified"]] == [mr.id]
    assert p.json()["over_limit"] == []


def test_change_cancelled_session_is_409(client, as_, db):
    s = _session(db)
    ms.cancel_session(db, s, "בוטל", _user(db, SEC))
    db.commit()
    r = client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(SEC), json=_body(db, reason="ניסיון"))
    assert r.status_code == 409 and r.json()["code"] == "invalid_status_transition"


# ---------------- ביטול (027) ----------------

def test_cancel_requires_reason(client, as_, db):
    s = _session(db)
    assert client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(SEC), json={"reason": ""}).status_code == 400
    assert db.get(MakeupSlot, s.id).status == SlotStatus.published


def test_cancel_returns_all_assignments_to_session_choice(client, as_, db):
    s = _session(db)
    placed = _placed(db, s)
    waiting = _placed(db, s, approve=False)
    db.commit()
    r = client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(SEC), json={"reason": "מחלה של המשגיחה"})
    assert r.status_code == 200, r.text
    assert r.json()["released"] == 2 and r.json()["status"] == "cancelled"
    db.expire_all()
    mr = db.get(MakeupRequest, placed.id)
    # הזכאות נשמרת: חזרה ל"אפשר לבחור מועד", בלי ניסיון חדש
    assert mr.status == MRStatus.awaiting_session_choice and mr.slot_id is None
    assert mr.debt.status == DebtStatus.in_progress and mr.eligibility_by_id is not None
    # M4: הממתינה לאישור נשארת ממתינה, בלי יום, ומתבקשת לבחור יום אחר (החלטה 319)
    w = db.get(MakeupRequest, waiting.id)
    assert w.status == MRStatus.awaiting_eligibility and w.slot_id is None
    students = {n.student_id for n in _notes(db, "session_cancelled") if n.student_id}
    assert {placed.debt.student_id, waiting.debt.student_id} <= students
    assert {n.user_id for n in _notes(db, "session_cancelled", s.id)} == {c.id for c in coordinators(db)}
    from app.models import VoiceCallItem
    assert db.query(VoiceCallItem).filter_by(request_id=placed.id, cancelled=False).count() == 0


def test_cancel_twice_or_held_session_is_409(client, as_, db):
    s = _session(db)
    assert client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(SEC), json={"reason": "א"}).status_code == 200
    assert client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(SEC), json={"reason": "ב"}).status_code == 409
    held = db.query(MakeupSlot).filter_by(status=SlotStatus.held).first()
    r = client.post(f"/api/makeup-sessions/{held.id}/cancel", headers=as_(SEC), json={"reason": "ג"})
    assert r.status_code == 409


def test_session_not_found_is_404(client, as_):
    assert client.get("/api/makeup-sessions/999999", headers=as_(SEC)).status_code == 404


# ---------------- צפייה לפי תחום (BR-20) ----------------

def test_coordinator_sees_only_examinees_of_her_subjects(client, as_, db):
    mine, other = _subject_of(db, COORD), _subject_of(db, KODESH)
    s = _session(db, [mine, other])
    a = _placed(db, s, mine)
    b = _placed(db, s, other)
    db.commit()
    seen = {x["request_id"] for x in client.get(f"/api/makeup-sessions/{s.id}", headers=as_(COORD)).json()["examinees"]}
    assert a.id in seen and b.id not in seen
    seen = {x["request_id"] for x in client.get(f"/api/makeup-sessions/{s.id}", headers=as_(SEC)).json()["examinees"]}
    assert {a.id, b.id} <= seen


# ---------------- טופס מבחן השלמה (036) ----------------

def _upload(client, headers, eid, name="טופס.pdf", data=PDF):
    return client.post(f"/api/events/{eid}/makeup-form", headers=headers,
                       files={"file": (name, data, "application/pdf")})


def _exam_of(db, username) -> Event:
    return db.query(Event).filter(Event.subject_id == _subject_of(db, username).id,
                                  Event.type == EventType.internal_exam).order_by(Event.id).first()


def test_upload_and_replace_form(client, as_, db):
    exam = _exam_of(db, COORD)
    r1 = _upload(client, as_(COORD), exam.id, "א.pdf")
    assert r1.status_code == 200, r1.text
    r2 = _upload(client, as_(SEC), exam.id, "ב.pdf")
    assert r2.status_code == 200 and r2.json()["replaced"] is True and r2.json()["file"]["name"] == "ב.pdf"
    db.expire_all()
    form = db.get(MakeupForm, exam.id)  # טופס אחד למבחן (PK original_event_id)
    assert form.file.name == "ב.pdf" and form.uploaded_by_id == _user(db, SEC).id
    h = db.query(History).filter_by(entity_type="event", entity_id=exam.id, action="החלפת טופס השלמה").order_by(History.id).all()
    assert h and h[-1].old_value == {"file": "א.pdf"}
    g = client.get(f"/api/events/{exam.id}/makeup-form", headers=as_(MGMT))
    assert g.status_code == 200 and g.json()["file"]["name"] == "ב.pdf" and g.json()["can_upload"] is False


@pytest.mark.parametrize("who,expected", [(STUDENT, 403), (MGMT, 403), (KODESH, 403), (COORD, 200), (SEC, 200),
                                          (SUPER, 200)])
def test_form_upload_permissions(client, as_, db, who, expected):
    exam = _exam_of(db, COORD)
    assert _upload(client, as_(who), exam.id).status_code == expected


def test_form_only_for_exams(client, as_, db):
    act = db.query(Event).filter(Event.type == EventType.activity).first()
    assert _upload(client, as_(SEC), act.id).status_code == 400


def test_session_page_lists_forms_per_exam(client, as_, db):
    s = _session(db)
    mr = _placed(db, s)
    db.commit()
    db.query(MakeupForm).filter_by(event_id=mr.debt.event_id).delete()
    db.commit()
    forms = client.get(f"/api/makeup-sessions/{s.id}", headers=as_(COORD)).json()["forms"]
    row = next(f for f in forms if f["event_id"] == mr.debt.event_id)
    assert row["form"] is None and row["can_upload"] is True and row["examinees"] == 1


# ---------------- המשימה makeups.missing_forms ----------------

def test_missing_form_job_notifies_coordinator_once(db):
    s = _session(db, offset=1)
    mr = _placed(db, s)
    db.query(MakeupForm).filter_by(event_id=mr.debt.event_id).delete()
    db.commit()
    key = f"missing-form-{mr.debt.event_id}-{s.id}-{s.date.isoformat()}"
    assert "makeups.missing_forms" in jobs.registry()
    run = jobs.run_job("makeups.missing_forms")
    assert run.status == "ok", run.error
    notes = db.query(Notification).filter_by(group_key=key).all()
    coord = mk.subject_coordinator(db, mr.debt)
    assert [n.user_id for n in notes] == [coord.id] and notes[0].needs_action
    # הרצה חוזרת (גם ביום אחר) לא שולחת שוב
    ms.notify_missing_forms(db)
    db.commit()
    assert db.query(Notification).filter_by(group_key=key).count() == 1


def test_missing_form_not_reported_with_form_or_far_session(client, as_, db):
    near = _session(db, offset=1)
    mr = _placed(db, near)
    far = _session(db, offset=40)
    mr_far = _placed(db, far)
    db.commit()
    assert _upload(client, as_(SEC), mr.debt.event_id).status_code == 200
    db.expire_all()
    found = {(s.id, e.id) for s, e, _ in ms.missing_forms(db)}
    assert (near.id, mr.debt.event_id) not in found
    assert (far.id, mr_far.debt.event_id) not in found


def test_missing_form_ignores_cancelled_sessions(db):
    s = _session(db, offset=1)
    mr = _placed(db, s)
    db.query(MakeupForm).filter_by(event_id=mr.debt.event_id).delete()
    ms.cancel_session(db, s, "בוטל", _user(db, SEC))
    db.commit()
    assert s.id not in {x.id for x, _, _ in ms.missing_forms(db)}


def test_missing_form_home_link_opens_files_tab(db):
    """FIX30 (#281): הקישור ממסך הבית פותח את לשונית הקבצים, שבה טופס ההשלמה (לשונית makeup לא קיימת)."""
    from app.services import home

    s = _session(db, offset=1)
    mr = _placed(db, s)
    db.query(MakeupForm).filter_by(event_id=mr.debt.event_id).delete()
    db.commit()
    coord = mk.subject_coordinator(db, mr.debt)
    items = [i for i in home.p_missing_forms(db, coord, {coord.id}) if i["id"] == mr.debt.event_id]
    assert items and items[0]["link"] == f"/events/{mr.debt.event_id}?tab=files"
def _missing_form_alert(db, s: MakeupSlot) -> tuple[MakeupRequest, Notification]:
    mr = _placed(db, s)
    db.query(MakeupForm).filter_by(event_id=mr.debt.event_id).delete()
    db.commit()
    ms.notify_missing_forms(db)
    db.commit()
    key = f"missing-form-{mr.debt.event_id}-{s.id}-{s.date.isoformat()}"
    n = db.query(Notification).filter_by(group_key=key).one()
    assert n.needs_action and n.handled_at is None
    return mr, n


def test_missing_form_alert_handled_after_upload(client, as_, db):
    """החלטה 1030: הטופס הועלה – ההתראה "חסר טופס השלמה" טופלה, ולא חוזרת בסיכום היומי."""
    s = _session(db, offset=1)
    mr, n = _missing_form_alert(db, s)
    assert _upload(client, as_(SEC), mr.debt.event_id).status_code == 200
    db.expire_all()
    n = db.get(Notification, n.id)
    assert n.handled_at is not None and n.handled_by_id == _user(db, SEC).id


def test_missing_form_alert_handled_when_session_cancelled(db):
    s = _session(db, offset=1)
    _mr, n = _missing_form_alert(db, s)
    ms.cancel_session(db, s, "בוטל", _user(db, SEC))
    db.commit()
    db.expire_all()
    assert db.get(Notification, n.id).handled_at is not None


def test_missing_form_job_closes_stale_alerts(db):
    """רשת ביטחון: הנבחנת שוחררה מהמועד (אין יותר טופס חסר), וההרצה הבאה של המשימה סוגרת את ההתראה."""
    s = _session(db, offset=1)
    mr, n = _missing_form_alert(db, s)
    mk.cancel_debt(db, mr.debt, _user(db, SEC), "בדיקה")
    db.commit()
    out = ms.notify_missing_forms(db)
    db.commit()
    db.expire_all()
    assert out["closed"] >= 1 and db.get(Notification, n.id).handled_at is not None


# ---------------- הרשאות לכל תפקיד ----------------

@pytest.mark.parametrize("who", ALL)
def test_permission_matrix_reads(client, as_, db, who):
    s = db.query(MakeupSlot).order_by(MakeupSlot.id).first()
    staff = who != STUDENT
    assert client.get("/api/makeup-sessions", headers=as_(who)).status_code == (200 if staff else 403)
    assert client.get(f"/api/makeup-sessions/{s.id}", headers=as_(who)).status_code == (200 if staff else 403)
    sec = who in (SEC, SUPER)
    assert client.get("/api/makeup-sessions/exam-options", headers=as_(who)).status_code == (200 if sec else 403)


@pytest.mark.parametrize("who", ALL)
def test_permission_matrix_writes(client, as_, db, who):
    s = _session(db)
    sec = who in (SEC, SUPER)
    assert client.post("/api/makeup-sessions", headers=as_(who), json=_body(db)).status_code == (200 if sec else 403)
    assert client.post(f"/api/makeup-sessions/{s.id}/preview", headers=as_(who),
                       json=_body(db)).status_code == (200 if sec else 403)
    assert client.patch(f"/api/makeup-sessions/{s.id}", headers=as_(who),
                        json=_body(db, reason="ר")).status_code == (200 if sec else 403)
    commenter = who in (SEC, SUPER, COORD, KODESH)
    assert client.post(f"/api/makeup-sessions/{s.id}/comments", headers=as_(who),
                       json={"text": "הערה"}).status_code == (200 if commenter else 403)
    assert client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(who),
                       json={"reason": "ר"}).status_code == (200 if sec else 403)


def test_no_token_is_401(client, db):
    s = db.query(MakeupSlot).first()
    assert client.get("/api/makeup-sessions").status_code == 401
    assert client.post("/api/makeup-sessions", json={}).status_code == 401
    assert client.post(f"/api/makeup-sessions/{s.id}/cancel", json={"reason": "x"}).status_code == 401
