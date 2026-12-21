"""משימה 005: מסכי מזכירות לניהול תלמידות ושיוכים (SH-01).

הוספה, עריכה ושיוך דרך ה-API, אירוע "השיוך השתנה" (GroupMembershipChanged, אפיון טכנולוגי §2.3),
היסטוריה, והרשאות בשרת לכל תפקיד.
"""
import uuid

import pytest

from app.models import Clash, EventParticipant, History, HomeClass, Notification, Specialization, Student
from app.services import bus
from app.services.util import with_check_digit

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)
WRITERS = {SEC, SUPER}  # מזכירת-על יורשת את הרשאות המזכירה


def _nid() -> str:
    return with_check_digit("2" + str(uuid.uuid4().int)[:7])


def _body(**kw):
    return {"first_name": "נועה", "last_name": "בדיקה", "national_id": _nid(), **kw}


@pytest.fixture()
def captured():
    """מאזין זמני ל-GroupMembershipChanged, שמוסר בסוף הבדיקה."""
    got: list[bus.GroupMembershipChanged] = []

    def listener(db, ev):
        got.append(ev)
    bus.subscribe(bus.GroupMembershipChanged)(listener)
    yield got
    bus._subs[bus.GroupMembershipChanged].remove(listener)


@pytest.fixture()
def cleanup(db):
    """מוחקת את התלמידות שנוצרו בבדיקה ואת מה שנוצר בעקבות השיוך שלהן."""
    ids: list[int] = []
    yield ids
    db.rollback()
    max_note = db.query(Notification.id).order_by(Notification.id.desc()).limit(1).scalar() or 0
    for sid in ids:
        db.query(EventParticipant).filter_by(student_id=sid).delete()
        db.query(Notification).filter_by(student_id=sid).delete()
        for c in db.query(Clash).filter(Clash.source == "join").all():
            if sid in (c.student_ids or []):
                db.delete(c)
        db.query(History).filter_by(entity_type="student", entity_id=sid).delete()
        s = db.get(Student, sid)
        if s is not None:
            s.specializations = []
            db.flush()
            db.delete(s)
    db.query(Notification).filter(Notification.kind == "join_clash", Notification.id <= max_note,
                                  Notification.title.like("%נועה בדיקה%")).delete(synchronize_session=False)
    db.commit()


def _actions(db, sid):
    db.expire_all()
    return [h.action for h in db.query(History).filter_by(entity_type="student", entity_id=sid).order_by(History.id)]


# ---------- המזכירה מוסיפה, עורכת ומשייכת ----------

def test_secretary_adds_edits_and_assigns(client, as_, db, cleanup, captured):
    h = as_(SEC)
    hc1, hc2 = db.query(HomeClass).order_by(HomeClass.id).limit(2).all()
    sp1, sp2 = db.query(Specialization).order_by(Specialization.id).limit(2).all()

    r = client.post("/api/students", headers=h, json=_body(home_class_id=hc1.id, specialization_ids=[sp1.id]))
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    cleanup.append(sid)
    assert r.json()["home_class_id"] == hc1.id
    assert [x["id"] for x in r.json()["specializations"]] == [sp1.id]
    # הוספה עם שיוך מפרסמת את האירוע עם הקבוצות שהצטרפה אליהן
    assert len(captured) == 1
    ev = captured[0]
    assert ev.student.id == sid and ev.actor.username == SEC
    assert sorted(ev.joined) == sorted([("home_class", hc1.id), ("specialization", sp1.id)]) and ev.left == []

    # עריכת פרטים ושיוך מחדש: כיתה אחרת, התמחות אחת נוספה ואחת הוסרה
    nid = r.json()["national_id"]
    r = client.put(f"/api/students/{sid}", headers=h, json={
        "first_name": "נועה", "last_name": "בדיקה", "national_id": nid, "phone": "050-1234567",
        "home_class_id": hc2.id, "specialization_ids": [sp2.id]})
    assert r.status_code == 200, r.text
    assert r.json()["phone"] == "050-1234567"
    assert r.json()["home_class_id"] == hc2.id
    assert [x["id"] for x in r.json()["specializations"]] == [sp2.id]
    assert len(captured) == 2
    assert sorted(captured[1].joined) == sorted([("home_class", hc2.id), ("specialization", sp2.id)])
    assert sorted(captured[1].left) == sorted([("home_class", hc1.id), ("specialization", sp1.id)])

    # השינויים נשמרו במסד ונרשמו בהיסטוריה
    db.expire_all()
    s = db.get(Student, sid)
    assert s.home_class_id == hc2.id and {x.id for x in s.specializations} == {sp2.id}
    assert _actions(db, sid) == ["הוספת תלמידה", "שינוי שיוך", "עריכת פרטים", "שינוי שיוך"]

    # החיפוש ברשימה מוצא אותה לפי ת"ז ולפי שם
    found = client.get(f"/api/students?q={nid}", headers=h).json()
    assert [x["id"] for x in found] == [sid]
    assert sid in {x["id"] for x in client.get("/api/students?q=נועה", headers=h).json()}
    # שם מלא (שם פרטי ושם משפחה יחד) וגם ת"ז חלקית
    assert sid in {x["id"] for x in client.get("/api/students?q=" + "נועה בדיקה", headers=h).json()}
    assert sid in {x["id"] for x in client.get(f"/api/students?q={nid[-4:]}", headers=h).json()}
    assert sid not in {x["id"] for x in client.get("/api/students?q=" + "נועה אחרת", headers=h).json()}


def test_edit_without_membership_change_publishes_nothing(client, as_, db, cleanup, captured):
    h = as_(SEC)
    hc = db.query(HomeClass).first()
    r = client.post("/api/students", headers=h, json=_body(home_class_id=hc.id))
    sid = r.json()["id"]
    cleanup.append(sid)
    captured.clear()
    r = client.put(f"/api/students/{sid}", headers=h, json={
        "first_name": "נועה", "last_name": "בדיקה", "national_id": r.json()["national_id"],
        "email": "noa@example.com", "home_class_id": hc.id, "specialization_ids": []})
    assert r.status_code == 200, r.text
    assert captured == []
    assert _actions(db, sid) == ["הוספת תלמידה", "שינוי שיוך", "עריכת פרטים"]


def test_create_without_groups_publishes_nothing(client, as_, cleanup, captured):
    r = client.post("/api/students", headers=as_(SEC), json=_body())
    assert r.status_code == 200, r.text
    cleanup.append(r.json()["id"])
    assert captured == []


def test_membership_change_reaches_events_module(client, as_, db, cleanup):
    """המאזין של מודול האירועים (auto_sync, E7) מקבל את האירוע: תלמידה שצורפה לכיתה נכנסת לאירועים העתידיים
    שלה, וגם לאירועים העתידיים של כל המוסד (החלטה 541)."""
    from app.services.auto_sync import future_events as _future_events
    from app.models import GroupType
    hc = next(c for c in db.query(HomeClass).all() if _future_events(db, GroupType.home_class, c.id).count())
    expected = ({e.id for e in _future_events(db, GroupType.home_class, hc.id)}
                | {e.id for e in _future_events(db, GroupType.institution, None)})
    r = client.post("/api/students", headers=as_(SEC), json=_body(home_class_id=hc.id))
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    cleanup.append(sid)
    db.expire_all()
    got = {p.event_id for p in db.query(EventParticipant).filter_by(student_id=sid)}
    assert got == expected


# ---------- הרשאות בשרת לכל תפקיד ----------

@pytest.mark.parametrize("who", ALL)
def test_write_endpoints_only_for_secretaries(client, as_, db, who):
    sid = db.query(Student.id).first()[0]
    h = as_(who)
    body = _body()
    calls = [
        ("post", "/api/students", body),
        ("put", f"/api/students/{sid}", body),
        ("post", f"/api/students/impact?student_id={sid}", body),
    ]
    for method, url, b in calls:
        if who in WRITERS and not url.startswith("/api/students/impact"):
            continue  # הוספה ועריכה בידי מזכירה נבדקות למעלה, בלי ליצור כאן נתונים
        r = getattr(client, method)(url, headers=h, json=b)
        expected = 200 if who in WRITERS else 403
        assert r.status_code == expected, f"{who} {method} {url}: {r.status_code} {r.text[:200]}"


def test_secretary_with_super_role_adds_and_edits(client, as_, db, cleanup):
    """מזכירת-על יורשת את ההוספה והעריכה של המזכירה."""
    h = as_(SUPER)
    r = client.post("/api/students", headers=h, json=_body())
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    cleanup.append(sid)
    r = client.put(f"/api/students/{sid}", headers=h, json=_body(first_name="שירה", national_id=r.json()["national_id"]))
    assert r.status_code == 200, r.text
    assert r.json()["first_name"] == "שירה"


def test_write_endpoints_require_login(client, db):
    sid = db.query(Student.id).first()[0]
    assert client.post("/api/students", json=_body()).status_code == 401
    assert client.put(f"/api/students/{sid}", json=_body()).status_code == 401
    assert client.post(f"/api/students/impact?student_id={sid}", json=_body()).status_code == 401
