"""משימה 017: אירוע בסיסי – מרכזת יוצרת מבחן פנימי לקבוצה שלה ורואה אותו ב"האירועים שלי".

עסקי §5.1.1, §9.1, §9.2, §10 · טכנולוגי §4.3 · UML §10.1 (מכונת המצבים של אירוע).
"""
from datetime import timedelta

from app.clock import today
from app.models import EventSource, EventStatus
from app.services.school_calendar import SchoolDays


def test_event_statuses_are_the_six_of_chapter_10():
    assert {s.value for s in EventStatus} == {
        "draft", "pending_approval", "published", "rejected", "expired", "cancelled"}


def test_event_source_is_manual_or_import():
    assert {s.value for s in EventSource} == {"manual", "import"}


def _future_day(db, days: int):
    return SchoolDays(db).next_school_day(today() + timedelta(days=days))


# ---------------- יצירה ורשימה ----------------

def _user(db, username: str):
    from app.models import User
    return db.query(User).filter_by(username=username).one()


def _ids(db, subject_name: str, spec_name: str) -> tuple[int, int]:
    from app.models import Specialization, Subject
    return (db.query(Subject).filter_by(name=subject_name).one().id,
            db.query(Specialization).filter_by(name=spec_name).one().id)


def _exam(db, subject_name: str, spec_name: str, d, **kw) -> dict:
    """השדות הבסיסיים של מבחן פנימי (עסקי §9.1)."""
    subject_id, spec_id = _ids(db, subject_name, spec_name)
    body = {"type": "internal_exam", "title": f"מבחן 017 – {subject_name}", "subject_id": subject_id,
            "group_type": "specialization", "group_id": spec_id, "date": d.isoformat(), "time": "09:00",
            "blocked_before": 0, "fixed": False, "confirm_load": True}
    body.update(kw)
    return body


MIRIAM_EXAM = ("לקויות למידה", "חינוך מיוחד")  # מקצוע והתמחות שבאחריות מרים
CHANA_EXAM = ("מבני נתונים", "מחשבים")  # של חנה


def test_coordinator_creates_internal_exam_and_sees_it_in_my_events(client, as_, db):
    body = _exam(db, *MIRIAM_EXAM, _future_day(db, 140))
    r = client.post("/api/events", headers=as_("miriam"), json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["saved"] is True and out["status"] == "published"
    eid = out["event"]["id"]

    mine = client.get("/api/events?scope=mine", headers=as_("miriam")).json()
    row = next(e for e in mine if e["id"] == eid)
    assert row["title"] == body["title"]
    assert row["type"] == "internal_exam"
    assert row["status"] == "published" and row["status_label"] == "מפורסם"
    assert row["date"] == body["date"] and row["time"] == "09:00"
    assert row["group"] == "חינוך מיוחד"
    assert row["owner"]["name"] == _user(db, "miriam").full_name
    assert row["source"] == "manual"


def test_coordinator_cannot_create_for_group_outside_her_scope(client, as_, db):
    from app.models import Event
    before = db.query(Event).count()
    body = _exam(db, "לקויות למידה", "מחשבים", _future_day(db, 141))  # התמחות של חנה
    r = client.post("/api/events", headers=as_("miriam"), json=body)
    assert r.status_code == 403
    assert r.json()["message_he"] == "אי אפשר ליצור אירוע לקבוצה שאינה באחריות המרכזת"
    db.expire_all()
    assert db.query(Event).count() == before


def test_coordinator_cannot_create_for_subject_outside_her_scope(client, as_, db):
    body = _exam(db, "מבני נתונים", "חינוך מיוחד", _future_day(db, 142))  # מקצוע של חנה, קבוצה של מרים
    r = client.post("/api/events", headers=as_("miriam"), json=body)
    assert r.status_code == 403


def test_my_events_shows_only_events_she_manages(client, as_, db):
    r = client.post("/api/events", headers=as_("chana"), json=_exam(db, *CHANA_EXAM, _future_day(db, 143)))
    assert r.status_code == 200, r.text
    chana_eid = r.json()["event"]["id"]
    mine = {e["id"] for e in client.get("/api/events?scope=mine", headers=as_("miriam")).json()}
    assert chana_eid not in mine
    assert chana_eid in {e["id"] for e in client.get("/api/events?scope=mine", headers=as_("chana")).json()}


def test_creation_is_recorded_in_history(client, as_, db):
    body = _exam(db, *MIRIAM_EXAM, _future_day(db, 144))
    eid = client.post("/api/events", headers=as_("miriam"), json=body).json()["event"]["id"]
    rows = client.get(f"/api/history/event/{eid}", headers=as_("miriam")).json()
    created = rows[0]
    assert created["action"] == "יצירה"
    assert created["actor"] == _user(db, "miriam").full_name
    assert created["typed_by"] is None
    assert created["new"]["title"] == body["title"]
    assert created["new"]["type"] == "internal_exam"
    assert created["new"]["source"] == "manual"
    assert [h["action"] for h in rows][:2] == ["יצירה", "פרסום"]


def test_secretary_creates_on_behalf_of_coordinator(client, as_, db):
    from app.models import User
    miriam = db.query(User).filter_by(username="miriam").one()
    body = _exam(db, *MIRIAM_EXAM, _future_day(db, 145), on_behalf_of=miriam.id)
    r = client.post("/api/events", headers=as_("sara"), json=body)
    assert r.status_code == 200, r.text
    eid = r.json()["event"]["id"]
    assert eid in {e["id"] for e in client.get("/api/events?scope=mine", headers=as_("miriam")).json()}
    created = client.get(f"/api/history/event/{eid}", headers=as_("miriam")).json()[0]
    assert created["actor"] == miriam.full_name
    assert created["typed_by"] == db.query(User).filter_by(username="sara").one().full_name


def test_secretary_on_behalf_is_still_limited_to_the_coordinators_scope(client, as_, db):
    from app.models import User
    miriam = db.query(User).filter_by(username="miriam").one()
    body = _exam(db, *CHANA_EXAM, _future_day(db, 146), on_behalf_of=miriam.id)
    assert client.post("/api/events", headers=as_("sara"), json=body).status_code == 403


# ---------------- מכונת המצבים (UML §10.1) ----------------

S = EventStatus
ALLOWED = {  # מהתרשים, ועוד ההרחבות של אב הטיפוס (החלטה 122)
    None: {S.draft, S.pending_approval, S.published},
    S.draft: {S.pending_approval, S.published},
    S.pending_approval: {S.published, S.rejected, S.expired, S.draft},
    S.rejected: {S.draft, S.pending_approval, S.published},
    S.expired: {S.draft, S.pending_approval, S.published},
    S.published: {S.cancelled},
    S.cancelled: set(),
}


def test_transition_table_matches_the_state_machine():
    from app.models import can_transition
    for old in [None, *S]:
        for new in S:
            expected = new in ALLOWED[old] or new == old
            assert can_transition(old, new) is expected, f"{old} -> {new}"


def test_illegal_transition_cannot_be_assigned():
    import pytest

    from app.models import Event, InvalidEventTransition
    e = Event(status=S.published)
    with pytest.raises(InvalidEventTransition):
        e.status = S.draft  # אחרי פרסום לא חוזרים לטיוטה
    e.status = S.cancelled
    with pytest.raises(InvalidEventTransition):
        e.status = S.published  # מבוטל הוא מצב סופי
    with pytest.raises(InvalidEventTransition):
        Event(status=S.rejected)  # אירוע לא נולד "נדחה"


def test_illegal_transition_through_the_api_is_409(client, as_, db):
    from app.models import Event
    from app.services.events import cancel_event
    eid = client.post("/api/events", headers=as_("miriam"),
                      json=_exam(db, *MIRIAM_EXAM, _future_day(db, 147))).json()["event"]["id"]
    e = db.get(Event, eid)
    cancel_event(db, e, "בדיקה", _user(db, "miriam"))
    db.commit()
    r = client.post(f"/api/events/{eid}/cancel", headers=as_("miriam"), json={"reason": "שוב"})
    assert r.status_code in (400, 409)
    db.expire_all()
    assert db.get(Event, eid).status == S.cancelled


# ---------------- מחיקה רק לפני פרסום (טכנולוגי §4) ----------------

def test_draft_can_be_deleted_and_deletion_is_recorded(client, as_, db):
    from app.models import Event
    r = client.post("/api/events", headers=as_("miriam"),
                    json=_exam(db, *MIRIAM_EXAM, _future_day(db, 148), draft=True))
    assert r.json()["status"] == "draft"
    eid = r.json()["event"]["id"]
    assert client.delete(f"/api/events/{eid}", headers=as_("miriam")).status_code == 200
    db.expire_all()
    assert db.get(Event, eid) is None
    actions = [h["action"] for h in client.get(f"/api/history/event/{eid}", headers=as_("sara")).json()]
    assert actions[-1] == "מחיקה"


def test_published_event_cannot_be_deleted(client, as_, db):
    from app.models import Event
    eid = client.post("/api/events", headers=as_("miriam"),
                      json=_exam(db, *MIRIAM_EXAM, _future_day(db, 149))).json()["event"]["id"]
    r = client.delete(f"/api/events/{eid}", headers=as_("miriam"))
    assert r.status_code == 409
    assert r.json()["code"] == "event_published"
    db.expire_all()
    assert db.get(Event, eid) is not None


def test_cancelled_event_cannot_be_deleted(client, as_, db):
    from app.models import Event
    e = db.query(Event).filter(Event.status == S.cancelled).first()
    if e is None:
        e = db.query(Event).filter(Event.status == S.published).first()
        e.status = S.cancelled
        db.commit()
    owner = e.owner.username
    assert client.delete(f"/api/events/{e.id}", headers=as_(owner)).status_code == 409


def test_other_coordinator_cannot_delete_a_draft(client, as_, db):
    eid = client.post("/api/events", headers=as_("miriam"),
                      json=_exam(db, *MIRIAM_EXAM, _future_day(db, 150), draft=True)).json()["event"]["id"]
    # טיוטה פרטית: מי שלא רואה אותה מקבלת 404 (החלטות 405, 985). leah ותלמידה – לא בתפקיד שמנהל אירועים (403)
    assert client.delete(f"/api/events/{eid}", headers=as_("chana")).status_code == 404
    assert client.delete(f"/api/events/{eid}", headers=as_("leah")).status_code == 403
    assert client.delete(f"/api/events/{eid}", headers=as_("talmida")).status_code == 403


# ---------------- FIX24 (#265): טיוטה פרטית – מי שלא רואה אותה גם לא מנהלת אותה ----------------

def _draft_calls(eid: int) -> list[tuple[str, str, dict]]:
    """כל הפעולות על אירוע לפי מזהה שמנהלת יכולה לעשות בטיוטה."""
    return [
        ("put", f"/api/events/{eid}", {"json": None}),
        ("delete", f"/api/events/{eid}", {}),
        ("post", f"/api/events/{eid}/files", {"files": {"file": ("a.pdf", b"%PDF-1.4 x", "application/pdf")}}),
        ("delete", f"/api/events/{eid}/files/999999", {}),
        ("get", f"/api/events/{eid}/candidates", {}),
        ("get", f"/api/events/{eid}/cancel/preview", {}),
        ("post", f"/api/events/{eid}/publish", {"json": {}}),
        ("patch", f"/api/events/{eid}/details", {"json": {"notes": "x"}}),
        ("post", f"/api/events/{eid}/change-date/preview", {"json": {"date": "2030-01-01"}}),
        ("post", f"/api/events/{eid}/cancel", {"json": {"reason": "x"}}),
        ("post", f"/api/events/{eid}/participants", {"json": {"reason": "x"}}),
        ("get", f"/api/events/{eid}/results", {}),
        ("get", f"/api/events/{eid}/makeup-form", {}),
    ]


def _assert_hidden(client, headers, eid: int, body: dict):
    assert client.get(f"/api/events/{eid}", headers=headers).status_code == 404
    for method, url, kw in _draft_calls(eid):
        if kw.get("json", 0) is None:
            kw = {"json": body}
        r = getattr(client, method)(url, headers=headers, **kw)
        assert r.status_code == 404, (method, url, r.status_code, r.text)
    # הערת תפקיד-על: מי שאינה תפקיד-על מקבלת 403 לפני הכול; תפקיד-על שלא רואה – 404
    assert client.post(f"/api/events/{eid}/notes", headers=headers, json={"text": "x"}).status_code in (403, 404)


def test_secretary_who_did_not_type_a_private_draft_cannot_touch_it(client, as_, db):
    body = _exam(db, *MIRIAM_EXAM, _future_day(db, 171), draft=True, on_behalf_of=_user(db, "miriam").id)
    eid = client.post("/api/events", headers=as_("sara"), json=body).json()["event"]["id"]
    _assert_hidden(client, as_("rivka"), eid, body)
    # rivka היא גם תפקיד-על: הערה על טיוטה שהיא לא רואה – 404
    assert client.post(f"/api/events/{eid}/notes", headers=as_("rivka"), json={"text": "x"}).status_code == 404
    from app.models import Event
    db.expire_all()
    e = db.get(Event, eid)
    assert e is not None and e.status == EventStatus.draft and not e.files


def test_kodesh_partner_cannot_touch_the_other_partners_private_draft(client, as_, db):
    from app.models import HomeClass, Subject
    hc = db.query(HomeClass).order_by(HomeClass.id).first()
    body = {"type": "internal_exam", "title": "FIX24 קודש", "subject_id": db.query(Subject).filter_by(name="השקפה").one().id,
            "group_type": "home_class", "group_id": hc.id, "date": _future_day(db, 172).isoformat(), "time": "09:00",
            "blocked_before": 0, "fixed": False, "confirm_load": True, "draft": True}
    r = client.post("/api/events", headers=as_("pessi"), json=body)
    assert r.status_code == 200, r.text
    eid = r.json()["event"]["id"]
    _assert_hidden(client, as_("bracha"), eid, body)
    # בעלת הטיוטה עדיין רואה ומנהלת
    assert client.get(f"/api/events/{eid}", headers=as_("pessi")).status_code == 200
    assert client.get(f"/api/events/{eid}/candidates", headers=as_("pessi")).status_code == 200
    assert client.put(f"/api/events/{eid}", headers=as_("pessi"), json={**body, "title": "FIX24 קודש 2"}).status_code == 200
    assert client.delete(f"/api/events/{eid}", headers=as_("pessi")).status_code == 200


def test_owner_and_typist_still_manage_a_private_draft(client, as_, db):
    body = _exam(db, *MIRIAM_EXAM, _future_day(db, 173), draft=True, on_behalf_of=_user(db, "miriam").id)
    eid = client.post("/api/events", headers=as_("sara"), json=body).json()["event"]["id"]
    for who in ("sara", "miriam"):
        h = as_(who)
        assert client.get(f"/api/events/{eid}", headers=h).status_code == 200
        assert client.get(f"/api/events/{eid}/candidates", headers=h).status_code == 200
        assert client.get(f"/api/events/{eid}/cancel/preview", headers=h).status_code == 200
        r = client.post(f"/api/events/{eid}/files", headers=h,
                        files={"file": ("a.pdf", b"%PDF-1.4 x", "application/pdf")})
        assert r.status_code == 200, r.text
        assert client.delete(f"/api/events/{eid}/files/{r.json()['id']}", headers=h).status_code == 200
        assert client.put(f"/api/events/{eid}", headers=h, json={**body, "title": f"FIX24 {who}"}).status_code == 200
    assert client.delete(f"/api/events/{eid}", headers=as_("sara")).status_code == 200


def test_published_event_is_not_hidden_by_the_draft_rule(client, as_, db):
    body = _exam(db, *MIRIAM_EXAM, _future_day(db, 174), on_behalf_of=_user(db, "miriam").id)
    r = client.post("/api/events", headers=as_("sara"), json=body)
    assert r.json()["event"]["status"] == "published", r.text
    eid = r.json()["event"]["id"]
    # מזכירה אחרת מנהלת אירוע שנוצר בשם מרכזת, כמו קודם
    assert client.get(f"/api/events/{eid}", headers=as_("rivka")).status_code == 200
    assert client.get(f"/api/events/{eid}/candidates", headers=as_("rivka")).status_code == 200
    assert client.get(f"/api/events/{eid}/cancel/preview", headers=as_("rivka")).status_code == 200
    assert client.post(f"/api/events/{eid}/notes", headers=as_("rivka"), json={"text": "x"}).status_code == 200
    # מרכזת אחרת עדיין מקבלת 403 ולא 404
    assert client.delete(f"/api/events/{eid}", headers=as_("chana")).status_code == 403


# ---------------- מיגרציה קדימה ואחורה, עם נתונים (טכנולוגי §15.3) ----------------

def test_migration_renames_pending_both_ways_and_keeps_rows(db):
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    from app.db import engine

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(root, "alembic"))
    db.close()

    def counts(c):
        return dict(c.execute(text("SELECT status, count(*) FROM events GROUP BY status")).all())

    with engine.connect() as c:
        before = counts(c)
        c.execute(text("INSERT INTO audit_log (entity, entity_id, action, new, at) "
                       "VALUES ('event', 0, 'בדיקת מיגרציה', '{\"status\": \"pending_approval\"}', now())"))
        c.commit()
    assert before.get("pending_approval")  # בנתוני הדמו יש אירוע שממתין לאישור
    try:
        command.downgrade(cfg, "b7e1c0d5a012")
        with engine.connect() as c:
            down = counts(c)
            assert down.get("pending") == before["pending_approval"] and "pending_approval" not in down
            assert c.execute(text("SELECT new->>'status' FROM audit_log WHERE action = 'בדיקת מיגרציה'")
                             ).scalar() == "pending"
    finally:
        command.upgrade(cfg, "head")
    with engine.connect() as c:
        assert counts(c) == before
        assert c.execute(text("SELECT new->>'status' FROM audit_log WHERE action = 'בדיקת מיגרציה'")
                         ).scalar() == "pending_approval"
        c.execute(text("DELETE FROM audit_log WHERE action = 'בדיקת מיגרציה'"))
        c.commit()


def test_database_rejects_unknown_status(db):
    import pytest
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    from app.models import Event
    eid = db.query(Event.id).first()[0]
    with pytest.raises(IntegrityError):
        db.execute(text("UPDATE events SET status = 'pending' WHERE id = :id"), {"id": eid})
    db.rollback()


# ---------------- הרשאות לכל תפקיד (טכנולוגי §15.3) ----------------

def test_create_permissions_per_role(client, as_, db):
    body = _exam(db, *MIRIAM_EXAM, _future_day(db, 151), draft=True)
    expected = {
        "miriam": 200,  # מרכזת, לקבוצה שלה
        "chana": 403,  # מרכזת אחרת: הקבוצה לא באחריותה
        "bracha": 403,  # ברכה: כיתות אם, לא ההתמחות הזו
        "sara": 400,  # מזכירה יוצרת רק בשם מרכזת
        "rivka": 400,  # מזכירה עם תפקיד-על
        "leah": 403,  # תפקיד-על: צפייה בלבד
        "talmida": 403,
    }
    got = {who: client.post("/api/events", headers=as_(who), json=body).status_code for who in expected}
    assert got == expected
    assert client.post("/api/events", json=body).status_code == 401


def test_my_events_permissions_per_role(client, as_):
    for who in ("miriam", "bracha", "sara", "rivka", "leah"):
        assert client.get("/api/events?scope=mine", headers=as_(who)).status_code == 200, who
    assert client.get("/api/events?scope=mine", headers=as_("talmida")).status_code == 403
    assert client.get("/api/events?scope=mine").status_code == 401


def test_my_events_is_exactly_what_she_may_manage(client, as_, db):
    """הרשימה מסוננת בשאילתה, ותואמת בדיוק ל-can_manage_event (וטיוטות רק של בעלת האירוע)."""
    from app.models import Event
    from app.security import can_manage_event
    for who in ("miriam", "chana", "bracha", "sara", "leah"):
        u = _user(db, who)
        expected = {e.id for e in db.query(Event).all()
                    if (e.owner_id == u.id or can_manage_event(db, u, e))
                    and not (e.status == S.draft and e.owner_id != u.id)}
        got = {e["id"] for e in client.get("/api/events?scope=mine", headers=as_(who)).json()}
        assert got == expected, who
