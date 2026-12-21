"""#260: מי ששינתה בפועל אירוע שפורסם נרשמת בהיסטוריה, ובעלת האירוע מקבלת הודעה אחת (החלטות 1580, 1581).

תיקון פרטים נבדק ב-test_event_edit.py (החלטות 535, 536). כאן: שינוי תאריך, ביטול, רשימה, קבצים ושרשרת.
כל אירוע בתאריך רחוק משלו, כדי שלא יתנגש בנתוני הדמו או בבדיקות אחרות.
"""
from contextlib import contextmanager
from datetime import time, timedelta
from itertools import count

import pytest

from app.clock import today
from app.models import (
    ApprovalRequest, Availability, CoordinatorPreference, Event, EventChange, EventStatus, EventType, GroupType, History, HomeClass,
    Notification, Subject, User,
)
from app.services.groups import build_participants, participant_ids
from app.services.school_calendar import SchoolDays

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
SUBJECT = {"miriam": "דידקטיקה בחינוך המיוחד", "chana": "מבני נתונים"}
OWNER_KINDS = ("on_behalf", "kodesh_partner", "event_fixed")
_n = count()


def _day(db):
    return SchoolDays(db).add(today(), 7000 + 4 * next(_n))


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _save(db, **kw) -> Event:
    fields = dict(type=EventType.internal_exam, time=time(9, 0), blocked_before=0, blocked_after=0, fixed=False,
                  postponable=True, allow_advance=True, status=EventStatus.published)
    fields.update(kw)
    e = Event(title=f"#260 מבחן {next(_n)}", **fields)
    db.add(e)
    db.flush()
    build_participants(db, e)
    db.commit()
    return e


def _exam(db, owner, d=None, **kw) -> Event:
    subj = db.query(Subject).filter_by(name=SUBJECT[owner]).one()
    return _save(db, subject_id=subj.id, group_type=GroupType.specialization, group_id=subj.specialization_id,
                 owner_id=_user(db, owner).id, date=d or _day(db), **kw)


def _kodesh(db, d=None, **kw) -> Event:
    hc = db.query(HomeClass).order_by(HomeClass.id).first()
    return _save(db, group_type=GroupType.home_class, group_id=hc.id, owner_id=_user(db, "bracha").id,
                 date=d or _day(db), **kw)


@contextmanager
def _substitute(db, away, sub):
    row = Availability(user_id=_user(db, away).id, substitute_id=_user(db, sub).id,
                       unavailable_until=today() + timedelta(days=1))
    db.add(row)
    db.commit()
    try:
        yield
    finally:
        db.delete(row)
        db.commit()


@contextmanager
def _subject_moved(db, owner, to):
    subj = db.query(Subject).filter_by(name=SUBJECT[owner]).one()
    old = subj.coordinator_id
    subj.coordinator_id = _user(db, to).id
    db.commit()
    try:
        yield
    finally:
        subj.coordinator_id = old
        db.commit()


@pytest.fixture(autouse=True)
def no_availability(db):
    db.query(Availability).delete()
    db.commit()
    yield
    db.query(Availability).delete()
    db.commit()


# מי פועלת: (הקלידה, בעלת האירוע, בשם מי נרשם, סוג ההודעה לבעלת האירוע)
CASES = {
    "partner": ("pessi", "bracha", "pessi", "kodesh_partner"),
    "subject_moved": ("chana", "miriam", "chana", "event_fixed"),
    "substitute": ("dvora", "miriam", "miriam", "on_behalf"),
    "secretary": ("sara", "miriam", "miriam", "on_behalf"),
}


@contextmanager
def _case(db, name):
    if name == "partner":
        yield _kodesh(db)
    elif name == "subject_moved":
        e = _exam(db, "miriam")
        with _subject_moved(db, "miriam", "chana"):
            yield e
    elif name == "substitute":
        with _substitute(db, "miriam", "dvora"):
            yield _exam(db, "miriam")
    else:
        yield _exam(db, "miriam", typed_by_id=_user(db, "sara").id)


def _do(client, as_, db, who, op, e):
    h, url = as_(who), f"/api/events/{e.id}"
    if op == "date":
        r = client.post(f"{url}/change-date", headers=h, json={"date": _day(db).isoformat(), "reason": "סיבה"})
        assert r.json().get("status") == "published", r.text
    elif op == "cancel":
        r = client.post(f"{url}/cancel", headers=h, json={"reason": "סיבה"})
    elif op == "list":
        r = client.post(f"{url}/participants", headers=h,
                        json={"remove": [min(participant_ids(e))], "reason": "סיבה"})
    else:
        r = client.post(f"{url}/files", headers=h, files={"file": ("x.pdf", PDF, "application/pdf")})
    assert r.status_code == 200, r.text


def _recorded(db, eid, action) -> tuple[str, str]:
    """(בשם מי, מי הקלידה), אחרי בדיקה ש-audit_log ו-event_changes מסכימים."""
    db.expire_all()
    h = db.query(History).filter_by(entity_type="event", entity_id=eid, action=action).one()
    ch = db.query(EventChange).filter_by(event_id=eid).one()
    assert (ch.actor_id, ch.typed_by_id) == (h.actor_id, h.typed_by_id)
    return h.actor.username, h.typed_by.username


def _notices(db, username, eid) -> list[Notification]:
    db.expire_all()
    return (db.query(Notification).filter_by(user_id=_user(db, username).id, link=f"/events/{eid}")
            .filter(Notification.kind.in_(OWNER_KINDS)).order_by(Notification.id).all())


ACTIONS = {"date": ("שינוי תאריך", "שינתה תאריך"), "cancel": ("ביטול", "ביטלה"),
           "list": ("שינוי רשימת נבחנות", "שינתה את רשימת הנבחנות"), "file": ("צירוף קובץ", "צירפה קובץ")}


@pytest.mark.parametrize("op", ACTIONS)
@pytest.mark.parametrize("case", CASES)
def test_who_acted_is_recorded_and_the_owner_gets_one_notice(client, as_, db, case, op):
    who, owner, actor, kind = CASES[case]
    action, did = ACTIONS[op]
    with _case(db, case) as e:
        _do(client, as_, db, who, op, e)
        assert _recorded(db, e.id, action) == (actor, who)
        notes = _notices(db, owner, e.id)
        [n] = notes
        on_behalf = " בשמך" if kind == "on_behalf" else ""
        assert n.kind == kind
        assert n.title == f"{_user(db, who).full_name} {did}{on_behalf}: {e.title}"


@pytest.mark.parametrize("op", ACTIONS)
def test_the_owner_herself_gets_no_notice(client, as_, db, op):
    e = _exam(db, "miriam")
    _do(client, as_, db, "miriam", op, e)
    assert _recorded(db, e.id, ACTIONS[op][0]) == ("miriam", "miriam")
    assert _notices(db, "miriam", e.id) == []


@pytest.fixture()
def prefs_off(db):
    """מרים וברכה כיבו ב"ההגדרות שלי" את ההודעה על רשימה וקבצים."""
    for name in ("miriam", "bracha"):
        db.add(CoordinatorPreference(user_id=_user(db, name).id, key="events.notify_list_and_files", value=False))
    db.commit()
    yield
    db.query(CoordinatorPreference).filter_by(key="events.notify_list_and_files").delete()
    db.commit()


@pytest.mark.parametrize("op", ACTIONS)
@pytest.mark.parametrize("case", CASES)
def test_owner_can_turn_off_only_list_and_file_notices(client, as_, db, prefs_off, case, op):
    who, owner, actor, _ = CASES[case]
    with _case(db, case) as e:
        _do(client, as_, db, who, op, e)
        assert _recorded(db, e.id, ACTIONS[op][0]) == (actor, who)  # בהיסטוריה נרשם תמיד
        assert len(_notices(db, owner, e.id)) == (0 if op in ("list", "file") else 1)


def test_several_files_are_one_notice_and_removal_is_another(client, as_, db):
    e = _exam(db, "miriam", typed_by_id=_user(db, "sara").id)
    h, url = as_("sara"), f"/api/events/{e.id}/files"
    ids = []
    for name in ("a.pdf", "b.pdf"):
        r = client.post(url, headers=h, files={"file": (name, PDF, "application/pdf")})
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    [n] = _notices(db, "miriam", e.id)
    assert n.body.splitlines() == ["a.pdf", "b.pdf"]
    assert client.delete(f"{url}/{ids[0]}", headers=h).status_code == 200
    added, removed = _notices(db, "miriam", e.id)
    assert "הסירה קובץ בשמך" in removed.title and removed.body == "a.pdf"


def test_files_of_an_unpublished_event_send_no_notice(client, as_, db):
    e = _exam(db, "miriam", typed_by_id=_user(db, "sara").id, status=EventStatus.pending_approval)
    r = client.post(f"/api/events/{e.id}/files", headers=as_("sara"), files={"file": ("a.pdf", PDF, "application/pdf")})
    assert r.status_code == 200, r.text
    assert _notices(db, "miriam", e.id) == []


# ---------------- בקשת אישור: המבקשת נשארת בעלת האירוע ----------------

def _ask_move(client, as_, who, e, d) -> int:
    r = client.post(f"/api/events/{e.id}/change-date", headers=as_(who),
                    json={"date": d.isoformat(), "reason": "סיבה", "send_request": True})
    assert r.status_code == 200 and r.json()["status"] == "pending", r.text
    return r.json()["request_id"]


def _approve(client, as_, db, rid, who):
    r = client.post(f"/api/approvals/{rid}/vote", headers=as_(who), json={"decision": "approved"})
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    db.expire_all()


def test_after_approval_the_history_shows_who_sent_and_who_approved(client, as_, db):
    e = _kodesh(db)
    other = _exam(db, "miriam")
    target = other.date
    assert participant_ids(e) & participant_ids(other)
    rid = _ask_move(client, as_, "pessi", e, target)
    db.expire_all()
    req = db.get(ApprovalRequest, rid)
    assert req.requester.username == "bracha"
    assert {v.approver.username for v in req.decisions} == {"miriam"}
    sent = db.query(History).filter_by(entity_type="approval", entity_id=rid, action="נשלחה").one()
    assert (sent.actor.username, sent.typed_by.username) == ("pessi", "pessi")
    # בשליחה: בעלת האירוע יודעת שהשותפה שלחה בקשה (FIX70, החלטה 1426), עם השם שלה
    sent_notices = _notices(db, "bracha", e.id)
    assert [n.title for n in sent_notices] == [f"פסי קינסטלכר שלחה בקשת שינוי תאריך: {e.title}"]
    _approve(client, as_, db, rid, "miriam")
    assert db.get(Event, e.id).date == target
    assert _recorded(db, e.id, "שינוי תאריך") == ("pessi", "pessi")
    h = db.query(History).filter_by(entity_type="event", entity_id=e.id, action="שינוי תאריך").one()
    assert h.approver.username == "miriam"
    # בביצוע: אין הודעה נוספת על שינוי התאריך – רק התשובה לבקשה, עם השם של מי ששלחה
    assert [n.id for n in _notices(db, "bracha", e.id)] == [n.id for n in sent_notices]
    [n] = db.query(Notification).filter_by(user_id=_user(db, "bracha").id, kind="approval_result", ref_id=rid)
    assert "הבקשה נשלחה על ידי פסי קינסטלכר" in n.body


def test_secretary_request_is_recorded_after_approval_in_the_owners_name(client, as_, db):
    e = _exam(db, "miriam", typed_by_id=_user(db, "sara").id)
    target = _exam(db, "chana").date
    rid = _ask_move(client, as_, "sara", e, target)
    _approve(client, as_, db, rid, "chana")
    assert _recorded(db, e.id, "שינוי תאריך") == ("miriam", "sara")


def test_who_must_approve_does_not_depend_on_who_acted(client, as_, db):
    """המקצוע של מרים עבר לחנה. ההתנגשות היא עם מבחן של חנה: האישור שלה נדרש כמו קודם, גם כשהיא עצמה מזיזה."""
    e = _exam(db, "miriam")
    target = _exam(db, "chana").date
    with _subject_moved(db, "miriam", "chana"):
        rid = _ask_move(client, as_, "chana", e, target)
        db.expire_all()
        req = db.get(ApprovalRequest, rid)
        assert req.requester.username == "miriam" and [v.approver.username for v in req.decisions] == ["chana"]


def test_list_change_with_a_clash_keeps_the_same_approver(client, as_, db):
    d = _day(db)
    mine, other = _kodesh(db, d), _exam(db, "miriam", d)
    sid = min(participant_ids(mine) & participant_ids(other))
    next(p for p in mine.participants if p.student_id == sid).manually_excluded = True
    db.commit()
    r = client.post(f"/api/events/{mine.id}/participants", headers=as_("pessi"), json={"add": [sid], "reason": "סיבה"})
    assert r.status_code == 200 and r.json()["pending"] == [sid], r.text
    rid = r.json()["request_id"]
    db.expire_all()
    req = db.get(ApprovalRequest, rid)
    assert req.requester.username == "bracha" and [v.approver.username for v in req.decisions] == ["miriam"]
    _approve(client, as_, db, rid, "miriam")
    h = db.query(History).filter_by(entity_type="event", entity_id=mine.id, action="שינוי רשימה אושר").one()
    assert (h.actor.username, h.approver.username) == ("pessi", "miriam")


# ---------------- שרשרת ----------------

def _chain(client, as_, who, e, d) -> int:
    r = client.post(f"/api/events/{e.id}/chain/preview", headers=as_(who), json={"date": d.isoformat()})
    steps = r.json()["chains"][0]["steps"]
    r = client.post(f"/api/events/{e.id}/chain", headers=as_(who), json={"steps": steps, "reason": "סיבה"})
    assert r.status_code == 200, r.text
    return r.json()["request_id"]


def test_chain_is_recorded_for_who_sent_it(client, as_, db):
    a, b = _exam(db, "miriam"), _exam(db, "chana")
    target = b.date
    with _subject_moved(db, "miriam", "dvora"):
        rid = _chain(client, as_, "dvora", a, target)
    _approve(client, as_, db, rid, "chana")
    assert db.get(ApprovalRequest, rid).requester.username == "miriam"
    for eid in (a.id, b.id):
        assert _recorded(db, eid, "שינוי תאריך (שרשרת)") == ("dvora", "dvora")
    done = db.query(History).filter_by(entity_type="approval", entity_id=rid, action="שרשרת בוצעה").one()
    assert (done.actor.username, done.approver.username) == ("dvora", "chana")


def test_chain_without_approvers_tells_the_owner(client, as_, db):
    a = _exam(db, "miriam")
    b = _exam(db, "miriam")
    with _subject_moved(db, "miriam", "dvora"):
        _chain(client, as_, "dvora", a, b.date)
    [n] = _notices(db, "miriam", a.id)
    assert n.kind == "event_fixed" and n.title.startswith("דבורה חזן ביצעה שרשרת החלפות")
