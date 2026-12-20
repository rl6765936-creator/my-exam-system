"""E6 (#155): תיקון פרטים אחרי הפרסום (077) ומסך היסטוריה לאירוע (088).

עסקי §5.1.5, §5.2.3 סעיף 6, §8.6, §12 #4 ו-#8 · טכנולוגי §4.3 (notify_students_on_edit), §4.4 (event_changes),
§10.2 (GET /audit) · החלטות 525–534.
"""
from contextlib import contextmanager
from datetime import timedelta

import pytest

from app.clock import today
from app.models import Availability, Event, EventChange, History, Notification, Specialization, Subject, User
from app.services.school_calendar import SchoolDays

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _day(db, offset: int):
    return SchoolDays(db).next_school_day(today() + timedelta(days=offset))


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _body(db, d, **kw) -> dict:
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    spec = db.query(Specialization).filter_by(name="חינוך מיוחד").one()
    body = {"type": "internal_exam", "title": "E6 – מבחן", "subject_id": subj.id, "group_type": "specialization",
            "group_id": spec.id, "date": d.isoformat(), "time": "09:00", "fixed": False, "blocked_before": 0,
            "duration_minutes": 90, "teacher_name": "המורה לאה", "description": "חומר: פרקים 1–3",
            "internal_notes": "לצוות בלבד", "confirm_load": True, "send_request": True}
    body.update(kw)
    return body


def _event(client, as_, db, offset, who="miriam", **kw) -> int:
    r = client.post("/api/events", headers=as_(who), json=_body(db, _day(db, offset), **kw))
    assert r.status_code == 200 and r.json()["saved"], r.text
    return r.json()["event"]["id"]


def _published(client, as_, db, offset, **kw) -> int:
    eid = _event(client, as_, db, offset, **kw)
    db.expire_all()
    if db.get(Event, eid).status.value != "published":
        pytest.skip("האירוע לא פורסם מיד (התנגשות בנתוני הדמו)")
    return eid


def _patch(client, as_, eid, who="miriam", **body):
    return client.patch(f"/api/events/{eid}/details", headers=as_(who), json=body)


def _student_notes(db, eid) -> list[Notification]:
    return (db.query(Notification)
            .filter(Notification.kind == "event_details", Notification.ref_type == "event", Notification.ref_id == eid)
            .all())


# ---------------- 077: רק השדות המותרים ----------------

@pytest.mark.parametrize("field,value", [
    ("date", "2030-01-01"), ("type", "trip"), ("group_type", "home_class"), ("group_id", 1), ("subject_id", 1),
    ("fixed", True), ("blocked_before", 3), ("postponable", True), ("status", "cancelled"), ("owner_id", 1),
    ("exclude_ids", [1]),
])
def test_fields_outside_the_allowed_list_are_rejected_by_the_server(client, as_, db, field, value):
    eid = _published(client, as_, db, 400)
    before = client.get(f"/api/events/{eid}", headers=as_("miriam")).json()
    r = _patch(client, as_, eid, title="שם חדש", **{field: value})
    assert r.status_code == 400, r.text
    assert r.json()["code"] == "field_not_editable"
    assert field in r.json()["details"]["fields"]
    after = client.get(f"/api/events/{eid}", headers=as_("miriam")).json()
    assert after["title"] == before["title"] and after["date"] == before["date"]


def test_owner_fixes_allowed_details_after_publish(client, as_, db):
    eid = _published(client, as_, db, 402)
    old_date = db.get(Event, eid).date
    r = _patch(client, as_, eid, title="מבחן מתוקן", description="פרקים 1–4", duration_minutes=120,
               teacher_name="המורה רחל", internal_notes="הערה חדשה", time="11:30")
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["title"], out["description"], out["duration_minutes"], out["teacher_name"], out["internal_notes"],
            out["time"]) == ("מבחן מתוקן", "פרקים 1–4", 120, "המורה רחל", "הערה חדשה", "11:30")
    db.expire_all()
    assert db.get(Event, eid).date == old_date  # שעה באותו יום: התאריך לא זז
    assert db.get(Event, eid).status.value == "published"


def test_optional_details_can_be_cleared(client, as_, db):
    eid = _published(client, as_, db, 404)
    r = _patch(client, as_, eid, teacher_name="", description=None, duration_minutes=None)
    assert r.status_code == 200, r.text
    db.expire_all()
    e = db.get(Event, eid)
    assert (e.teacher_name, e.description, e.duration_minutes) == (None, None, None)


@pytest.mark.parametrize("body", [{"title": "  "}, {"title": None}, {"time": None}, {"duration_minutes": 0}])
def test_required_details_stay_valid(client, as_, db, body):
    eid = _published(client, as_, db, 406)
    r = _patch(client, as_, eid, **body)
    assert r.status_code == 400, r.text


def test_details_fix_is_only_after_publish(client, as_, db):
    eid = _event(client, as_, db, 408, draft=True)
    r = _patch(client, as_, eid, title="טיוטה")
    assert r.status_code == 400
    assert "לפני הפרסום" in r.json()["message_he"]


def test_cancelled_event_cannot_be_fixed(client, as_, db):
    eid = _published(client, as_, db, 410)
    assert client.post(f"/api/events/{eid}/cancel", headers=as_("miriam"), json={"reason": "בדיקה"}).status_code == 200
    assert _patch(client, as_, eid, title="אחרי ביטול").status_code == 400


def test_time_change_on_a_busy_day_needs_no_new_approval(client, as_, db):
    """מנוע ההתנגשויות עובד לפי ימים (BR-02): שינוי שעה באותו יום לא משנה ממצאים ולא שולח בקשת אישור."""
    eid = _published(client, as_, db, 412)
    r = _patch(client, as_, eid, time="13:00")
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Event, eid).status.value == "published"


# ---------------- 077: תיבת "לעדכן את התלמידות" ----------------

def test_students_are_notified_by_default(client, as_, db):
    eid = _published(client, as_, db, 414)
    assert _patch(client, as_, eid, time="10:15").status_code == 200
    db.expire_all()
    notes = _student_notes(db, eid)
    assert notes and all(n.user_id or n.student_id for n in notes)
    assert "10:15" in notes[0].body
    assert db.get(Event, eid).notify_students_on_edit is True


def test_unchecked_box_sends_no_student_notification(client, as_, db):
    eid = _published(client, as_, db, 416)
    assert _patch(client, as_, eid, time="10:45", notify_students=False).status_code == 200
    db.expire_all()
    assert _student_notes(db, eid) == []
    assert db.get(Event, eid).notify_students_on_edit is False


def test_internal_notes_only_never_reach_students(client, as_, db):
    eid = _published(client, as_, db, 418)
    assert _patch(client, as_, eid, internal_notes="רק לצוות").status_code == 200
    db.expire_all()
    assert _student_notes(db, eid) == []


def test_student_notification_names_what_changed(client, as_, db):
    eid = _published(client, as_, db, 420)
    assert _patch(client, as_, eid, teacher_name="המורה דבורה").status_code == 200
    db.expire_all()
    n = _student_notes(db, eid)[0]
    assert "מורה" in n.body and "לצוות" not in n.body


# ---------------- 077: היסטוריה ----------------

def test_details_fix_is_recorded_in_history_and_event_changes(client, as_, db):
    eid = _published(client, as_, db, 422)
    assert _patch(client, as_, eid, title="שם מתוקן", time="12:00", internal_notes="x").status_code == 200
    db.expire_all()
    h = db.query(History).filter_by(entity_type="event", entity_id=eid, action="תיקון פרטים").one()
    assert h.old_value["title"] == "E6 – מבחן" and h.new_value["title"] == "שם מתוקן"
    assert h.new_value["time"] == "12:00:00"
    assert h.actor_id == _user(db, "miriam").id
    ch = db.query(EventChange).filter_by(event_id=eid).one()
    assert ch.change_type == "details"
    assert ch.old_value["title"] == "E6 – מבחן" and ch.new_value["title"] == "שם מתוקן"
    assert ch.notify_students is True
    assert ch.actor_id == _user(db, "miriam").id


def test_nothing_changed_records_nothing(client, as_, db):
    eid = _published(client, as_, db, 424)
    assert _patch(client, as_, eid, title="E6 – מבחן").status_code == 200
    db.expire_all()
    assert db.query(EventChange).filter_by(event_id=eid).count() == 0
    assert _student_notes(db, eid) == []


def test_secretary_fix_on_behalf_records_who_typed(client, as_, db):
    miriam = _user(db, "miriam")
    eid = _published(client, as_, db, 426, who="sara", on_behalf_of=miriam.id)
    assert _patch(client, as_, eid, who="sara", time="08:30").status_code == 200
    db.expire_all()
    h = db.query(History).filter_by(entity_type="event", entity_id=eid, action="תיקון פרטים").one()
    assert h.actor_id == miriam.id and h.typed_by_id == _user(db, "sara").id
    ch = db.query(EventChange).filter_by(event_id=eid).one()
    assert ch.actor_id == miriam.id and ch.typed_by_id == _user(db, "sara").id


def _owner_notices(db, username, eid) -> list[str]:
    """סוגי ההודעות שבעלת האירוע קיבלה עליו ממי שפעלה במקומה, לפי סדר."""
    db.expire_all()
    rows = (db.query(Notification).filter_by(user_id=_user(db, username).id, link=f"/events/{eid}")
            .filter(Notification.kind.in_(["on_behalf", "kodesh_partner"])).order_by(Notification.id))
    return [n.kind for n in rows]


def test_coordinator_gets_one_notice_when_the_secretary_fixed_in_her_name(client, as_, db):
    eid = _published(client, as_, db, 436, who="sara", on_behalf_of=_user(db, "miriam").id)
    before = _owner_notices(db, "miriam", eid)
    assert _patch(client, as_, eid, who="sara", time="08:45").status_code == 200
    assert _owner_notices(db, "miriam", eid) == before + ["on_behalf"]


def test_kodesh_partner_fix_sends_the_owner_one_notice(client, as_, db):
    """פסי מתקנת אירוע של ברכה (כל המוסד): ברכה מקבלת הודעה אחת, בלי "תוקנו בשמך" נוסף."""
    eid = _published(client, as_, db, 438, who="bracha", type="activity", group_type="institution", group_id=None,
                     subject_id=None)
    assert _patch(client, as_, eid, who="pessi", time="08:15").status_code == 200
    assert _owner_notices(db, "bracha", eid) == ["kodesh_partner"]


def _notices(db, username, eid) -> list[Notification]:
    db.expire_all()
    return (db.query(Notification).filter_by(user_id=_user(db, username).id, link=f"/events/{eid}")
            .filter(Notification.kind.in_(["on_behalf", "kodesh_partner", "event_fixed"]))
            .order_by(Notification.id).all())


def _who_fixed(db, eid) -> tuple[str, str]:
    """(בשם מי, מי הקלידה) של תיקון הפרטים, אחרי בדיקה ש-audit_log ו-event_changes מסכימים."""
    db.expire_all()
    h = db.query(History).filter_by(entity_type="event", entity_id=eid, action="תיקון פרטים").one()
    ch = db.query(EventChange).filter_by(event_id=eid, change_type="details").one()
    assert (ch.actor_id, ch.typed_by_id) == (h.actor_id, h.typed_by_id)
    return h.actor.username, h.typed_by.username


@contextmanager
def _substitute(db, away, sub):
    """sub מחליפה את away עד מחר. בסוף הנתונים חוזרים לקדמותם."""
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
def _subject_moved_to(db, username):
    """המקצוע של אירועי הבדיקה עובר ממרים למרכזת אחרת; האירועים שכבר נוצרו נשארים של מרים."""
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    old = subj.coordinator_id
    subj.coordinator_id = _user(db, username).id
    db.commit()
    try:
        yield
    finally:
        subj.coordinator_id = old
        db.commit()


INSTITUTION = {"type": "activity", "group_type": "institution", "group_id": None, "subject_id": None}


def test_kodesh_fix_reaches_an_owner_without_the_kodesh_permission(client, as_, db):
    """סעיף 3 בסקירה של #195 (החלטה 536): הרשאת הקודש הוסרה מברכה אחרי שיצרה אירוע לכל המוסד. פסי מתקנת –
    ברכה, שעדיין בעלת האירוע, מקבלת הודעה אחת, ולא "בשמך"."""
    eid = _published(client, as_, db, 460, who="bracha", **INSTITUTION)
    bracha = _user(db, "bracha")
    perms = bracha.perms
    bracha.perms = []
    db.commit()
    try:
        assert _patch(client, as_, eid, who="pessi", time="08:15").status_code == 200
    finally:
        _user(db, "bracha").perms = perms
        db.commit()
    [n] = _notices(db, "bracha", eid)
    assert n.kind == "event_fixed" and "פסי קינסטלכר" in n.title and "בשמך" not in n.title
    assert n.body == "שעה"
    assert _who_fixed(db, eid) == ("pessi", "pessi")


def test_kodesh_partner_is_recorded_as_the_one_who_fixed(client, as_, db):
    """סעיף 4 (החלטה 535): בעלות משותפת – פסי פועלת בזכות עצמה, וההיסטוריה מראה אותה ולא את ברכה."""
    eid = _published(client, as_, db, 462, who="bracha", **INSTITUTION)
    assert _patch(client, as_, eid, who="pessi", time="08:15").status_code == 200
    assert _who_fixed(db, eid) == ("pessi", "pessi")
    last = _audit(client, as_, eid, who="bracha").json()[-1]
    assert (last["actor"], last["typed_by"]) == ("פסי קינסטלכר", None)


def test_new_subject_coordinator_is_recorded_as_the_one_who_fixed(client, as_, db):
    """סעיף 4 (החלטה 535): המקצוע הועבר לחנה, והיא מתקנת אירוע של מרים בזכות עצמה."""
    eid = _published(client, as_, db, 464)
    with _subject_moved_to(db, "chana"):
        assert _patch(client, as_, eid, who="chana", time="08:15").status_code == 200
    assert _who_fixed(db, eid) == ("chana", "chana")
    [n] = _notices(db, "miriam", eid)
    assert n.kind == "event_fixed" and "חנה וולף" in n.title and "בשמך" not in n.title


def test_substitute_fix_is_recorded_in_the_owners_name(client, as_, db):
    """מחליפה פועלת בשם המרכזת (אפיון ההרשאות: "מי פעלה ובשם מי"), ולכן כאן נשארת הודעת "בשמך"."""
    eid = _published(client, as_, db, 466)
    with _substitute(db, "miriam", "dvora"):
        assert _patch(client, as_, eid, who="dvora", time="08:15").status_code == 200
    assert _who_fixed(db, eid) == ("miriam", "dvora")
    assert [n.kind for n in _notices(db, "miriam", eid)] == ["on_behalf"]


def test_substitute_of_the_new_subject_coordinator_acts_in_her_name(client, as_, db):
    """דבורה מחליפה את חנה, שקיבלה את המקצוע: הפעולה בשם חנה, ולא בשם מרים שהאירוע שלה."""
    eid = _published(client, as_, db, 468)
    with _subject_moved_to(db, "chana"), _substitute(db, "chana", "dvora"):
        assert _patch(client, as_, eid, who="dvora", time="08:15").status_code == 200
    assert _who_fixed(db, eid) == ("chana", "dvora")
    assert [n.kind for n in _notices(db, "chana", eid)] == ["on_behalf"]
    assert [n.kind for n in _notices(db, "miriam", eid)] == ["event_fixed"]


def test_secretary_fix_of_a_kodesh_event_sends_the_owner_one_notice(client, as_, db):
    """מזכירה אינה השותפה לקודש: ברכה מקבלת "בשמך" בלבד, בלי הודעת שותפה נוספת."""
    eid = _published(client, as_, db, 470, who="sara", on_behalf_of=_user(db, "bracha").id, **INSTITUTION)
    before = len(_notices(db, "bracha", eid))
    assert _patch(client, as_, eid, who="sara", time="08:15").status_code == 200
    assert [n.kind for n in _notices(db, "bracha", eid)][before:] == ["on_behalf"]
    assert _who_fixed(db, eid) == ("bracha", "sara")


# ---------------- 077: קבצים ----------------

def test_owner_removes_an_attached_file_and_it_is_recorded(client, as_, db):
    eid = _published(client, as_, db, 428)
    up = client.post(f"/api/events/{eid}/files", headers=as_("miriam"),
                     files={"file": ("דף.pdf", PDF, "application/pdf")})
    fid = up.json()["id"]
    r = client.delete(f"/api/events/{eid}/files/{fid}", headers=as_("miriam"))
    assert r.status_code == 200, r.text
    assert client.get(f"/api/events/{eid}", headers=as_("miriam")).json()["files"] == []
    db.expire_all()
    assert db.query(History).filter_by(entity_type="event", entity_id=eid, action="הסרת קובץ").one().old_value == {
        "file": "דף.pdf"}
    assert client.delete(f"/api/events/{eid}/files/{fid}", headers=as_("miriam")).status_code == 404


# ---------------- 077: הרשאות לכל תפקיד ----------------

ROLES = [("miriam", 200), ("chana", 403), ("bracha", 403), ("sara", 403), ("rivka", 403), ("leah", 403),
         ("talmida", 403)]


@pytest.mark.parametrize("who,code", ROLES)
def test_details_fix_permissions_per_role(client, as_, db, who, code):
    eid = _published(client, as_, db, 430)
    r = _patch(client, as_, eid, who=who, teacher_name=f"מורה של {who}")
    assert r.status_code == code, r.text


@pytest.mark.parametrize("who,code", [("sara", 200), ("rivka", 200), ("miriam", 200), ("chana", 403), ("leah", 403)])
def test_details_fix_on_event_created_on_behalf(client, as_, db, who, code):
    """אירוע שמזכירה הקלידה בשם מרכזת: המרכזת והמזכירות (can_manage_event, created_on_behalf) – כן; אחרות – לא."""
    eid = _published(client, as_, db, 432, who="sara", on_behalf_of=_user(db, "miriam").id)
    assert _patch(client, as_, eid, who=who, teacher_name="x").status_code == code


@pytest.mark.parametrize("who,code", ROLES)
def test_remove_file_permissions_per_role(client, as_, db, who, code):
    eid = _published(client, as_, db, 434)
    fid = client.post(f"/api/events/{eid}/files", headers=as_("miriam"),
                      files={"file": ("x.pdf", PDF, "application/pdf")}).json()["id"]
    assert client.delete(f"/api/events/{eid}/files/{fid}", headers=as_(who)).status_code == code


def test_unauthenticated_details_fix_is_401(client, db):
    assert client.patch("/api/events/1/details", json={"title": "x"}).status_code == 401


# ---------------- 088: מסך היסטוריה – GET /audit?entity=&entity_id= ----------------

def _audit(client, as_, eid, who="miriam", entity="event"):
    return client.get(f"/api/audit?entity={entity}&entity_id={eid}", headers=as_(who))


def test_audit_lists_every_change_in_time_order_with_who_and_when(client, as_, db):
    eid = _published(client, as_, db, 440)
    assert _patch(client, as_, eid, time="12:30", teacher_name="המורה חיה").status_code == 200
    r = _audit(client, as_, eid)
    assert r.status_code == 200, r.text
    rows = r.json()
    actions = [h["action"] for h in rows]
    assert actions[0] == "יצירה" and actions[-1] == "תיקון פרטים"
    assert [h["at"] for h in rows] == sorted(h["at"] for h in rows)
    last = rows[-1]
    assert last["actor"] == "מרים דהן" and last["typed_by"] is None
    for key in ("at", "action", "actor", "typed_by", "approver", "reason", "changes"):
        assert key in last


def test_audit_fields_are_readable_hebrew(client, as_, db):
    eid = _published(client, as_, db, 442)
    assert _patch(client, as_, eid, time="12:45", duration_minutes=60, internal_notes="").status_code == 200
    rows = _audit(client, as_, eid).json()
    fix = {c["field"]: c for c in rows[-1]["changes"]}
    assert fix["time"]["label"] == "שעה" and (fix["time"]["old"], fix["time"]["new"]) == ("09:00", "12:45")
    assert fix["duration_minutes"]["label"] == "משך" and fix["duration_minutes"]["new"] == "60 דקות"
    assert fix["internal_notes"]["label"] == "הערות פנימיות" and fix["internal_notes"]["new"] == "—"
    created = {c["field"]: c for c in rows[0]["changes"]}
    assert created["type"]["label"] == "סוג" and created["type"]["new"] == "מבחן פנימי"
    assert created["owner_id"]["label"] == "מרכזת" and created["owner_id"]["new"] == "מרים דהן"
    assert created["group_id"]["label"] == "קבוצה" and created["group_id"]["new"] == "חינוך מיוחד"
    assert created["subject_id"]["new"] == "לקויות למידה"
    assert created["group_type"]["new"] == "התמחות"
    assert created["date"]["new"].startswith("יום ")
    # אף תווית לא נשארת כשם שדה באנגלית
    for h in rows:
        for c in h["changes"]:
            assert not c["label"].isascii(), c


def test_audit_attendance_rows_are_readable(client, as_, db):
    """רשומות שמודול הנוכחות (A1) והסנכרון (E7) כותבים להיסטוריה של המבחן: בלי "פרט" ובלי שם התלמידה פעמיים."""
    from app.services import history
    eid = _published(client, as_, db, 450)
    sid = db.get(Event, eid).participants[0].student_id
    name = db.get(Event, eid).participants[0].student.full_name
    history.record(db, "event", eid, "תיקון נוכחות/תוצאה", actor=_user(db, "miriam"),
                   old={"student_id": sid, "student": name, "status": "טרם הוזן"},
                   new={"student_id": sid, "student": name, "status": "נעדרה"})
    history.record(db, "event", eid, "אישור רשימת נעדרות ולא-עברו", actor=_user(db, "miriam"),
                   new={"absent": 1, "failed": 0, "not_entered": 2})
    history.record(db, "event", eid, "סומן לטיפול: נופל על יום שאינו יום לימודים", new={"name": "חנוכה"})  # E7
    db.commit()
    fix, approve, holiday = _audit(client, as_, eid).json()[-3:]
    assert [(c["label"], c["new"]) for c in holiday["changes"]] == [("שם", "חנוכה")]
    history.record(db, "event", eid, "ייבוא מהלוח", new={"import_id": 7})  # E8
    db.commit()
    assert [(c["label"], c["new"]) for c in _audit(client, as_, eid).json()[-1]["changes"]] == [("מספר ייבוא", "7")]
    assert [(c["label"], c["old"], c["new"]) for c in fix["changes"]] == [
        ("תלמידה", name, name), ("סטטוס", "טרם הוזן", "נעדרה")]
    assert [(c["label"], c["new"]) for c in approve["changes"]] == [
        ("נעדרו", "1"), ("לא עברו", "0"), ("טרם הוזן", "2")]


@pytest.mark.parametrize("kind,label", [("create", "יצירה"), ("date", "שינוי תאריך"), ("list", "שינוי רשימה"),
                                        ("chain", "שרשרת החלפות")])
def test_audit_action_names_are_hebrew(client, as_, db, kind, label):
    from app.services import history
    eid = _published(client, as_, db, 452)
    history.record(db, "event", eid, f"נשלחה בקשת אישור ({kind})", actor=_user(db, "miriam"))
    db.commit()
    assert _audit(client, as_, eid).json()[-1]["action"] == f"נשלחה בקשת אישור ({label})"


def test_audit_shows_typed_by_and_reason(client, as_, db):
    miriam = _user(db, "miriam")
    eid = _published(client, as_, db, 444, who="sara", on_behalf_of=miriam.id)
    assert client.post(f"/api/events/{eid}/cancel", headers=as_("sara"), json={"reason": "הכיתה בטיול"}).status_code == 200
    last = _audit(client, as_, eid).json()[-1]
    assert last["action"] == "ביטול" and last["reason"] == "הכיתה בטיול"
    assert last["actor"] == "מרים דהן"
    assert last["typed_by"] == _user(db, "sara").full_name
    status = {c["field"]: c for c in last["changes"]}["status"]
    assert (status["label"], status["old"], status["new"]) == ("סטטוס", "מפורסם", "בוטל")


def test_audit_unknown_entity_is_404(client, as_, db):
    assert _audit(client, as_, 1, entity="nothing").status_code == 404


@pytest.mark.parametrize("who,code", [("miriam", 200), ("chana", 403), ("bracha", 403), ("sara", 200),
                                      ("rivka", 200), ("leah", 200), ("talmida", 403)])
def test_audit_permissions_per_role(client, as_, db, who, code):
    eid = _published(client, as_, db, 446)
    assert _audit(client, as_, eid, who=who).status_code == code


def test_audit_secretary_view_follows_the_setting(client, as_, db):
    from app.models import Setting
    from app.services import app_settings
    eid = _published(client, as_, db, 448)
    row = db.get(Setting, "history.secretary_view")
    old = row.value
    try:
        row.value = "none"
        db.commit()
        app_settings.invalidate()
        assert _audit(client, as_, eid, who="sara").status_code == 403
    finally:
        row.value = old
        db.commit()
        app_settings.invalidate()
    assert _audit(client, as_, eid, who="sara").status_code == 200


@pytest.mark.parametrize("offset,path", [(454, "/api/audit?entity=event&entity_id={}"), (456, "/api/history/event/{}"),
                                         (458, "/api/events/{}/history")])
def test_draft_history_is_private_like_the_draft(client, as_, db, offset, path):
    """מועד לא סופי (החלטות 405, 534): ההיסטוריה רק לבעלת האירוע ולמי שהקלידה אותו. אחרי הפרסום – כרגיל."""
    eid = _event(client, as_, db, offset, who="sara", on_behalf_of=_user(db, "miriam").id, draft=True)
    codes = {w: client.get(path.format(eid), headers=as_(w)).status_code
             for w in ("miriam", "sara", "rivka", "leah", "chana", "bracha", "talmida")}
    assert codes == {"miriam": 200, "sara": 200, "rivka": 404, "leah": 404, "chana": 404, "bracha": 404,
                     "talmida": 403}
    r = client.post(f"/api/events/{eid}/publish", headers=as_("miriam"), json={"confirm_load": True})
    assert r.status_code == 200 and r.json()["status"] == "published", r.text
    assert client.get(path.format(eid), headers=as_("rivka")).status_code == 200
    assert client.get(path.format(eid), headers=as_("leah")).status_code == 200


def test_audit_unauthenticated_is_401(client):
    assert client.get("/api/audit?entity=event&entity_id=1").status_code == 401
