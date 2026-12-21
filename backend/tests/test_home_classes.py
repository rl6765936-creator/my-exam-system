"""U11 (#452): מסך ניהול כיתות אם – הרשאות, שם כפול, מחיקה חסומה והיסטוריה (החלטות 1620–1623)."""
from datetime import time, timedelta
from itertools import count

import pytest

from app.clock import today
from app.models import Event, EventParticipant, EventStatus, EventType, GroupType, History, HomeClass, Student, User
from app.services.util import with_check_digit

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)
ALLOWED = {SEC, SUPER, MGMT}  # מזכירה, מזכירה עם תפקיד-על, תפקיד-על לבדו

_n = count()


def _name() -> str:
    return f"U11 כיתה {next(_n)}"


@pytest.fixture()
def made(db):
    """כיתות, תלמידות ואירועים שנוצרו בבדיקה, ונמחקים בסוף."""
    rows: list = []
    yield rows
    keys = [(type(r), r.id) for r in rows if r is not None]  # לפני rollback, כל עוד המזהים טעונים
    db.rollback()
    for model, oid in reversed(keys):
        if model is Student:  # שיבוץ אוטומטי לאירועי כל המוסד
            db.query(EventParticipant).filter(EventParticipant.student_id == oid).delete()
        db.query(model).filter(model.id == oid).delete()
    db.commit()


def _class(db, made, year: int | None = 2028) -> HomeClass:
    h = HomeClass(name=_name(), graduation_year=year)
    db.add(h)
    db.commit()
    made.append(h)
    return h


def _hist(db, hid, action) -> list[History]:
    return db.query(History).filter_by(entity_type="home_class", entity_id=hid, action=action).all()


@pytest.mark.parametrize("who", ALL)
def test_list_permissions(client, as_, who):
    r = client.get("/api/home-classes", headers=as_(who))
    assert r.status_code == (200 if who in ALLOWED else 403), r.text


def test_no_login_401(client):
    assert client.get("/api/home-classes").status_code == 401
    assert client.post("/api/home-classes", json={"name": "x"}).status_code == 401


@pytest.mark.parametrize("who", ALL)
def test_write_permissions(client, as_, db, made, who):
    h = _class(db, made)
    name = _name()
    r = client.post("/api/home-classes", json={"name": name, "graduation_year": 2029}, headers=as_(who))
    assert r.status_code == (200 if who in ALLOWED else 403), r.text
    r2 = client.put(f"/api/home-classes/{h.id}", json={"name": h.name, "graduation_year": 2030}, headers=as_(who))
    assert r2.status_code == (200 if who in ALLOWED else 403), r2.text
    victim = _class(db, made)
    r3 = client.delete(f"/api/home-classes/{victim.id}", headers=as_(who))
    assert r3.status_code == (200 if who in ALLOWED else 403), r3.text


def test_create_edit_delete_with_history(client, as_, db, made):
    name = _name()
    r = client.post("/api/home-classes", json={"name": f"  {name}  ", "graduation_year": 2028}, headers=as_(SEC))
    assert r.status_code == 200, r.text
    out = r.json()  # נמחקת בסוף הבדיקה עצמה
    assert out["name"] == name and out["graduation_year"] == 2028
    assert out["student_count"] == 0 and out["delete_block"] is None
    add = _hist(db, out["id"], "הוספת כיתה")
    assert len(add) == 1 and add[0].new_value == {"name": name, "graduation_year": 2028}

    # מופיעה ברשימה ובנתוני הבסיס (עם שנת הסיום)
    lst = client.get("/api/home-classes", headers=as_(MGMT)).json()
    assert any(x["id"] == out["id"] for x in lst)
    base = client.get("/api/basedata", headers=as_(COORD)).json()["home_classes"]
    assert {"id": out["id"], "name": name, "graduation_year": 2028} in base

    r = client.put(f"/api/home-classes/{out['id']}", json={"name": name, "graduation_year": 2029}, headers=as_(MGMT))
    assert r.status_code == 200, r.text
    db.expire_all()
    ed = _hist(db, out["id"], "עריכת כיתה")
    assert len(ed) == 1 and ed[0].old_value == {"graduation_year": 2028} and ed[0].new_value == {"graduation_year": 2029}

    # שמירה בלי שינוי לא נרשמת
    client.put(f"/api/home-classes/{out['id']}", json={"name": name, "graduation_year": 2029}, headers=as_(MGMT))
    assert len(_hist(db, out["id"], "עריכת כיתה")) == 1

    r = client.delete(f"/api/home-classes/{out['id']}", headers=as_(SEC))
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(HomeClass, out["id"]) is None
    assert len(_hist(db, out["id"], "מחיקת כיתה")) == 1


def test_duplicate_name_same_year_rejected(client, as_, db, made):
    h = _class(db, made, 2028)
    r = client.post("/api/home-classes", json={"name": h.name, "graduation_year": 2028}, headers=as_(SEC))
    assert r.status_code == 400
    assert "כבר יש כיתה בשם" in r.json()["message_he"]
    # רווחים מסביב לא עוקפים את הבדיקה
    r = client.post("/api/home-classes", json={"name": f" {h.name} ", "graduation_year": 2028}, headers=as_(SEC))
    assert r.status_code == 400


def test_same_name_other_year_allowed(client, as_, db, made):
    h = _class(db, made, 2028)
    r = client.post("/api/home-classes", json={"name": h.name, "graduation_year": 2029}, headers=as_(SEC))
    assert r.status_code == 200, r.text
    made.append(db.get(HomeClass, r.json()["id"]))


def test_duplicate_without_year_rejected(client, as_, db, made):
    h = _class(db, made, None)
    r = client.post("/api/home-classes", json={"name": h.name}, headers=as_(SEC))
    assert r.status_code == 400
    assert "בלי שנת סיום" in r.json()["message_he"]


def test_edit_into_duplicate_rejected(client, as_, db, made):
    a = _class(db, made, 2028)
    b = _class(db, made, 2028)
    r = client.put(f"/api/home-classes/{b.id}", json={"name": a.name, "graduation_year": 2028}, headers=as_(SEC))
    assert r.status_code == 400
    db.expire_all()
    assert db.get(HomeClass, b.id).name == b.name


def test_db_constraint_blocks_duplicate(db, made):
    """גם בלי הבדיקה בשירות (שמירה מקבילה), המסד לא מקבל כפילות – גם כששתיהן בלי שנה."""
    from sqlalchemy.exc import IntegrityError
    h = _class(db, made, None)
    db.add(HomeClass(name=h.name, graduation_year=None))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


@pytest.mark.parametrize("body,msg", [
    ({"name": "   "}, "יש למלא שם כיתה"),
    ({"name": "א" * 101}, "ארוך מדי"),
    ({"name": "U11 כיתה שנה", "graduation_year": 1800}, "שנת הסיום אינה תקינה"),
])
def test_invalid_input(client, as_, body, msg):
    r = client.post("/api/home-classes", json=body, headers=as_(SEC))
    assert r.status_code == 400
    assert msg in r.json()["message_he"]


def test_delete_blocked_when_students_assigned(client, as_, db, made):
    h = _class(db, made)
    sts = []
    for i in range(2):
        st = Student(first_name="U11", last_name=f"תלמידה {i}", home_class_id=h.id,
                     national_id=with_check_digit(str(77000000 + next(_n) * 13 + i)))
        db.add(st)
        sts.append(st)
    db.commit()
    made.extend(sts)
    lst = {x["id"]: x for x in client.get("/api/home-classes", headers=as_(SEC)).json()}
    assert lst[h.id]["student_count"] == 2
    assert "2 תלמידות" in lst[h.id]["delete_block"]
    r = client.delete(f"/api/home-classes/{h.id}", headers=as_(SEC))
    assert r.status_code == 400
    assert "משויכות אליה 2 תלמידות" in r.json()["message_he"]
    db.expire_all()
    assert db.get(HomeClass, h.id) is not None
    assert not _hist(db, h.id, "מחיקת כיתה")


def test_delete_blocked_one_student_singular(client, as_, db, made):
    h = _class(db, made)
    st = Student(first_name="U11", last_name="יחידה", home_class_id=h.id,
                 national_id=with_check_digit(str(78000000 + next(_n) * 13)))
    db.add(st)
    db.commit()
    made.append(st)
    r = client.delete(f"/api/home-classes/{h.id}", headers=as_(SEC))
    assert r.status_code == 400
    assert "משויכת אליה תלמידה אחת" in r.json()["message_he"]


@pytest.mark.parametrize("status", [EventStatus.published, EventStatus.cancelled])
def test_delete_blocked_when_class_has_events(client, as_, db, made, status):
    h = _class(db, made)
    owner = db.query(User).filter_by(username="miriam").one()
    e = Event(type=EventType.activity, title="U11 פעילות", group_type=GroupType.home_class, group_id=h.id,
              date=today() + timedelta(days=30), time=time(9, 0), owner_id=owner.id, status=EventStatus.draft)
    db.add(e)
    db.flush()
    e.status = EventStatus.published
    db.flush()
    if status == EventStatus.cancelled:
        e.status = EventStatus.cancelled
    db.commit()
    made.append(e)
    r = client.delete(f"/api/home-classes/{h.id}", headers=as_(MGMT))
    assert r.status_code == 400
    assert "אירוע אחד" in r.json()["message_he"]
    db.expire_all()
    assert db.get(HomeClass, h.id) is not None


def test_not_found(client, as_):
    assert client.put("/api/home-classes/999999", json={"name": "x"}, headers=as_(SEC)).status_code == 404
    assert client.delete("/api/home-classes/999999", headers=as_(SEC)).status_code == 404


def test_new_class_usable_for_student(client, as_, db, made):
    """כיתה שנוספה במסך אפשר לשייך אליה תלמידה (בלי זה אי אפשר להקים מוסד אמיתי)."""
    r = client.post("/api/home-classes", json={"name": _name(), "graduation_year": 2028}, headers=as_(SEC))
    hid = r.json()["id"]
    made.append(db.get(HomeClass, hid))
    nid = with_check_digit(str(79000000 + next(_n) * 13))
    r = client.post("/api/students", headers=as_(SEC), json={
        "first_name": "U11", "last_name": "חדשה", "national_id": nid, "home_class_id": hid, "specialization_ids": []})
    assert r.status_code == 200, r.text
    made.append(db.get(Student, r.json()["id"]))
    lst = {x["id"]: x for x in client.get("/api/home-classes", headers=as_(SEC)).json()}
    assert lst[hid]["student_count"] == 1
