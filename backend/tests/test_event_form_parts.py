"""E1 (#145): קבצים והערות פנימיות (060), אחראיות קודש (061), מזכירה בשם מרכזת (062).

עסקי §9.1, §2, §10, §5.1.6 · טכנולוגי §3.1, §4.3, §4.7 · החלטות 186–189.
"""
from datetime import timedelta

import pytest

from app.clock import today
from app.models import Event, EventParticipant, History, HomeClass, Specialization, Student, StudentStatus, Subject, User
from app.services import digest
from app.services.school_calendar import SchoolDays

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _day(db, offset: int):
    return SchoolDays(db).next_school_day(today() + timedelta(days=offset))


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _miriam_body(db, d, **kw) -> dict:
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    spec = db.query(Specialization).filter_by(name="חינוך מיוחד").one()
    body = {"type": "internal_exam", "title": "E1 – מבחן", "subject_id": subj.id, "group_type": "specialization",
            "group_id": spec.id, "date": d.isoformat(), "time": "09:00", "fixed": False, "blocked_before": 0,
            "description": "לתלמידות", "internal_notes": "סוד של הצוות", "confirm_load": True, "send_request": True}
    body.update(kw)
    return body


def _published(client, as_, db, offset, who="miriam", **kw) -> int:
    r = client.post("/api/events", headers=as_(who), json=_miriam_body(db, _day(db, offset), **kw))
    assert r.status_code == 200 and r.json()["saved"], r.text
    return r.json()["event"]["id"]


# ---------------- 060: קבצים והערות פנימיות ----------------

def test_files_and_internal_notes_are_saved_for_staff(client, as_, db):
    eid = _published(client, as_, db, 320)
    up = client.post(f"/api/events/{eid}/files", headers=as_("miriam"),
                     files={"file": ("דף נוסחאות.pdf", PDF, "application/pdf")})
    assert up.status_code == 200, up.text
    e = client.get(f"/api/events/{eid}", headers=as_("miriam")).json()
    assert e["internal_notes"] == "סוד של הצוות"
    assert [f["name"] for f in e["files"]] == ["דף נוסחאות.pdf"]
    # עדכון ההערות אחרי הפרסום
    r = client.patch(f"/api/events/{eid}/details", headers=as_("miriam"), json={"internal_notes": "עודכן"})
    assert r.json()["internal_notes"] == "עודכן"


def test_student_api_never_returns_files_or_internal_notes(client, as_, db):
    # טיול בתוך שנת הלימודים הנוכחית (הלוח של התלמידה מוגבל לשנה), בלי התנגשות מבחנים
    eid = _published(client, as_, db, 160, type="trip", subject_id=None)
    client.post(f"/api/events/{eid}/files", headers=as_("miriam"), files={"file": ("פנימי.pdf", PDF, "application/pdf")})
    talmida = db.query(User).filter_by(username="talmida").one()
    assert db.query(EventParticipant).filter_by(event_id=eid, student_id=talmida.student_id).count() == 1
    h = as_("talmida")
    listing = client.get("/api/me/events", headers=h)
    assert listing.status_code == 200
    mine = [x for x in listing.json()["items"] if x.get("id") == eid]
    assert mine, "התלמידה רואה את האירוע"
    one = client.get(f"/api/me/events/{eid}", headers=h)
    assert one.status_code == 200
    for payload in (mine[0], one.json()):
        text = str(payload)
        assert "internal_notes" not in payload and "files" not in payload
        assert "סוד של הצוות" not in text and "פנימי.pdf" not in text
    assert one.json()["description"] == "לתלמידות"
    # וגם לא דרך ה-API של הצוות
    assert client.get(f"/api/events/{eid}", headers=h).status_code == 403


@pytest.mark.parametrize("who,code", [
    ("miriam", 200),  # בעלת האירוע
    # טיוטה פרטית של מרים: מי שאינה בעלת האירוע ולא הקלידה אותו מקבלת 404 (החלטות 405, 985)
    ("sara", 404), ("rivka", 404), ("chana", 404), ("bracha", 404),
    ("leah", 403), ("talmida", 403),  # תפקיד שלא מנהל אירועים
])
def test_attach_file_permissions_per_role(client, as_, db, who, code):
    eid = _published(client, as_, db, 324, draft=True)
    r = client.post(f"/api/events/{eid}/files", headers=as_(who), files={"file": ("x.pdf", PDF, "application/pdf")})
    assert r.status_code == code, r.text


def test_secretary_attaches_file_to_event_she_created_on_behalf(client, as_, db):
    eid = _published(client, as_, db, 326, who="sara", draft=True, on_behalf_of=_user(db, "miriam").id)
    r = client.post(f"/api/events/{eid}/files", headers=as_("sara"), files={"file": ("x.pdf", PDF, "application/pdf")})
    assert r.status_code == 200, r.text


# ---------------- 061: אחראיות קודש ----------------

def _kodesh_body(db, group_type, group_id, d, type_="internal_exam", **kw) -> dict:
    subj = db.query(Subject).filter_by(is_kodesh=True).first()
    body = {"type": type_, "title": f"קודש – {type_}", "subject_id": subj.id if type_ == "internal_exam" else None,
            "group_type": group_type, "group_id": group_id, "date": d.isoformat(), "time": "09:00", "fixed": False,
            "blocked_before": 0, "draft": True}
    body.update(kw)
    return body


def test_kodesh_coordinator_creates_exam_for_a_home_class(client, as_, db):
    hc = db.query(HomeClass).order_by(HomeClass.id).first()
    r = client.post("/api/events", headers=as_("bracha"), json=_kodesh_body(db, "home_class", hc.id, _day(db, 330)))
    assert r.status_code == 200, r.text
    e = db.get(Event, r.json()["event"]["id"])
    expected = {s.id for s in db.query(Student).filter_by(home_class_id=hc.id, status=StudentStatus.active)}
    assert {p.student_id for p in e.participants} == expected and expected


def test_institution_event_includes_every_active_student(client, as_, db):
    r = client.post("/api/events", headers=as_("bracha"),
                    json=_kodesh_body(db, "institution", None, _day(db, 332), type_="activity"))
    assert r.status_code == 200, r.text
    db.expire_all()
    e = db.get(Event, r.json()["event"]["id"])
    active = {s.id for s in db.query(Student).filter_by(status=StudentStatus.active)}
    assert {p.student_id for p in e.participants} == active
    assert db.query(Student).filter(Student.status != StudentStatus.active).count() > 0  # יש לא-פעילות, והן לא נכללו


def test_exam_for_the_whole_institution_is_not_allowed(client, as_, db):
    r = client.post("/api/events", headers=as_("bracha"), json=_kodesh_body(db, "institution", None, _day(db, 334)))
    assert r.status_code == 403


def test_regular_coordinator_cannot_choose_the_whole_institution(client, as_, db):
    groups = client.get("/api/me", headers=as_("miriam")).json()["groups"]
    assert all(g["group_type"] != "institution" for g in groups)
    assert all(g["group_type"] != "home_class" for g in groups)
    kodesh = client.get("/api/me", headers=as_("bracha")).json()["groups"]
    assert any(g["group_type"] == "institution" for g in kodesh)
    r = client.post("/api/events", headers=as_("miriam"),
                    json=_kodesh_body(db, "institution", None, _day(db, 336), type_="trip"))
    assert r.status_code == 403
    hc = db.query(HomeClass).first()
    assert client.post("/api/events", headers=as_("miriam"),
                       json=_kodesh_body(db, "home_class", hc.id, _day(db, 336), type_="trip")).status_code == 403


@pytest.mark.parametrize("who,code", [
    ("bracha", 200), ("miriam", 403), ("chana", 403), ("sara", 400), ("rivka", 400), ("leah", 403), ("talmida", 403),
])
def test_institution_event_permissions_per_role(client, as_, db, who, code):
    body = _kodesh_body(db, "institution", None, _day(db, 338), type_="trip")
    assert client.post("/api/events", headers=as_(who), json=body).status_code == code


# ---------------- 062: מזכירה בשם מרכזת ----------------

@pytest.mark.parametrize("draft", [False, True])
def test_secretary_on_behalf_owner_typed_by_history_and_digest(client, as_, db, draft):
    miriam, sara = _user(db, "miriam"), _user(db, "sara")
    body = _miriam_body(db, _day(db, 340 + int(draft) * 2), on_behalf_of=miriam.id, draft=draft,
                        title=f"E1 – בשם מרים (טיוטה={draft})")
    r = client.post("/api/events", headers=as_("sara"), json=body)
    assert r.status_code == 200, r.text
    eid = r.json()["event"]["id"]
    db.expire_all()
    e = db.get(Event, eid)
    assert e.owner_id == miriam.id and e.typed_by_id == sara.id  # שייך למרכזת, ונשמר מי הקלידה
    h = db.query(History).filter_by(entity_type="event", entity_id=eid).order_by(History.id).first()
    assert h.actor_id == miriam.id and h.typed_by_id == sara.id
    items = [it.title for it in digest.collect(db, miriam)]
    assert any("נוצר בשמך" in t and e.title in t for t in items), items
    # האירוע באחריות המרכזת: היא מנהלת אותו, ורואה בו "מי הקלידה"
    view = client.get(f"/api/events/{eid}", headers=as_("miriam")).json()
    assert view["can_manage"] is True and view["typed_by"] == sara.full_name


def test_coordinator_own_event_has_no_typed_by_notice(client, as_, db):
    miriam = _user(db, "miriam")
    eid = _published(client, as_, db, 346)
    assert db.get(Event, eid).typed_by_id == miriam.id
    assert not any(str(eid) in (it.title or "") for it in digest.collect(db, miriam) if "נוצר בשמך" in it.title)


def test_on_behalf_must_be_a_coordinator(client, as_, db):
    body = _miriam_body(db, _day(db, 348), on_behalf_of=_user(db, "sara").id)
    assert client.post("/api/events", headers=as_("rivka"), json=body).status_code == 400


def test_only_secretaries_may_act_on_behalf(client, as_, db):
    """מרכזת ששולחת on_behalf_of – השדה לא משפיע, והאירוע נשאר שלה (ושל הקבוצה שלה בלבד)."""
    body = _miriam_body(db, _day(db, 350), on_behalf_of=_user(db, "chana").id, draft=True)
    r = client.post("/api/events", headers=as_("miriam"), json=body)
    assert r.status_code == 200
    assert db.get(Event, r.json()["event"]["id"]).owner_id == _user(db, "miriam").id
