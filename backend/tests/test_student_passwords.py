"""U13 (#454): סיסמאות זמניות לכיתות אם שלמות – הרשאות, בחירה, החלפה בכניסה הראשונה, ושהסיסמה לא נשמרת גלויה."""
import logging

import pytest

from app.clock import now
from app.models import History, HomeClass, Student, StudentStatus, User
from app.security import hash_password

URL = "/api/student-passwords"


@pytest.fixture()
def klass(db):
    """שתי כיתות בדיקה: באחת תלמידה בלי חשבון, תלמידה עם חשבון שכבר נכנסה, ובוגרת; בשנייה תלמידה אחת."""
    a, b = HomeClass(name="בדיקה U13 – א"), HomeClass(name="בדיקה U13 – ב")
    db.add_all([a, b])
    db.flush()
    s_new = Student(first_name="אין", last_name="חשבון", national_id="000045401", home_class_id=a.id)
    s_old = Student(first_name="כבר", last_name="נכנסה", national_id="000045402", home_class_id=a.id)
    s_grad = Student(first_name="בוגרת", last_name="מהכיתה", national_id="000045403", home_class_id=a.id,
                     status=StudentStatus.graduate)
    s_b = Student(first_name="בכיתה", last_name="שנייה", national_id="000045404", home_class_id=b.id)
    db.add_all([s_new, s_old, s_grad, s_b])
    db.flush()
    old_user = User(username="student-000045402", full_name=s_old.full_name, password_hash=hash_password("Old-12345"),
                    roles=["student"], student_id=s_old.id, last_login_at=now())
    db.add(old_user)
    db.commit()
    yield {"a": a.id, "b": b.id, "new": s_new.id, "old": s_old.id, "grad": s_grad.id, "b1": s_b.id}
    db.rollback()
    ids = [s_new.id, s_old.id, s_grad.id, s_b.id]
    uids = [u for (u,) in db.query(User.id).filter(User.student_id.in_(ids))]
    # החלפת סיסמה נרשמת בהיסטוריה בשם התלמידה עצמה
    db.query(History).filter((History.actor_id.in_(uids)) | (History.typed_by_id.in_(uids))).delete(
        synchronize_session=False)
    db.query(User).filter(User.id.in_(uids)).delete(synchronize_session=False)
    db.query(Student).filter(Student.id.in_(ids)).delete(synchronize_session=False)
    db.query(HomeClass).filter(HomeClass.id.in_([a.id, b.id])).delete(synchronize_session=False)
    db.commit()


def _login(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def _create(client, as_, body, who="sara"):
    p = client.post(f"{URL}/preview", json=body, headers=as_(who))
    assert p.status_code == 200, p.text
    return client.post(URL, json={**body, "expected_count": p.json()["count"]}, headers=as_(who))


def test_preview_counts_and_replacements(client, as_, klass):
    r = client.post(f"{URL}/preview", json={"home_class_ids": [klass["a"]]}, headers=as_("sara"))
    assert r.status_code == 200
    # הבוגרת לא נכללת; לאחת מהשתיים כבר יש סיסמה שתוחלף
    assert r.json() == {"count": 2, "replacing": 1, "home_classes": ["בדיקה U13 – א"]}
    r = client.post(f"{URL}/preview", json={"home_class_ids": [klass["a"], klass["b"]]}, headers=as_("sara"))
    assert r.json()["count"] == 3


def test_only_students_without_an_active_account(client, as_, klass):
    body = {"home_class_ids": [klass["a"]], "only_without_account": True}
    r = client.post(f"{URL}/preview", json=body, headers=as_("sara"))
    assert r.json()["count"] == 1 and r.json()["replacing"] == 0
    r = _create(client, as_, body)
    assert [n["student_id"] for n in r.json()["notes"]] == [klass["new"]]


def test_classes_summary(client, as_, klass):
    r = client.get(f"{URL}/classes", headers=as_("sara"))
    row = next(c for c in r.json() if c["id"] == klass["a"])
    assert row == {"id": klass["a"], "name": "בדיקה U13 – א", "students": 2, "with_active_account": 1,
                   "without_active_account": 1}


def test_create_gives_temp_passwords_that_must_be_changed_at_first_login(client, as_, db, klass):
    r = _create(client, as_, {"home_class_ids": [klass["a"], klass["b"]]})
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    notes = r.json()["notes"]
    assert r.json()["count"] == 3 and len(notes) == 3
    assert [n["home_class"] for n in notes] == ["בדיקה U13 – א", "בדיקה U13 – א", "בדיקה U13 – ב"]
    assert len({n["temp_password"] for n in notes}) == 3
    old = next(n for n in notes if n["student_id"] == klass["old"])
    assert _login(client, "000045402", "Old-12345").status_code == 401  # הסיסמה הקודמת הוחלפה
    for n in notes:
        r = _login(client, n["login"], n["temp_password"])
        assert r.status_code == 200 and r.json()["user"]["must_change_password"] is True
    # עד שמחליפה – חסומה בכל השאר; אחרי ההחלפה – נכנסת עם החדשה
    tok = {"Authorization": f"Bearer {_login(client, old['login'], old['temp_password']).json()['token']}"}
    assert client.get("/api/me/events", headers=tok).status_code == 403
    r = client.post("/api/auth/change-password", headers=tok,
                    json={"current_password": old["temp_password"], "new_password": "New-Pass-1234"})
    assert r.status_code == 200, r.text
    assert _login(client, old["login"], "New-Pass-1234").json()["user"]["must_change_password"] is False


def test_passwords_are_not_stored_in_clear(client, as_, db, klass, caplog):
    caplog.set_level(logging.DEBUG)
    notes = _create(client, as_, {"home_class_ids": [klass["a"], klass["b"]]}).json()["notes"]
    db.expire_all()
    users = db.query(User).filter(User.student_id.in_([n["student_id"] for n in notes])).all()
    hist = db.query(History).filter(History.entity_type == "user").order_by(History.id.desc()).limit(50).all()
    for n in notes:
        temp = n["temp_password"]
        assert all(temp not in (u.password_hash or "") for u in users)
        assert all(temp not in str(h.new_value) and temp not in str(h.old_value) and temp not in str(h.reason)
                   for h in hist)
        assert temp not in caplog.text


def test_history_records_who_and_how_many(client, as_, db, klass):
    _create(client, as_, {"home_class_ids": [klass["a"]]})
    sara = db.query(User).filter_by(username="sara").one()
    h = (db.query(History).filter_by(entity_type="user", entity_id=sara.id, action="יצירת סיסמאות זמניות לכיתות")
         .order_by(History.id.desc()).first())
    assert h.actor_id == sara.id
    assert h.new_value == {"count": 2, "replaced": 1, "home_classes": ["בדיקה U13 – א"], "only_without_account": False}
    new_user = db.query(User).filter_by(student_id=klass["new"]).one()
    actions = [x.action for x in db.query(History).filter_by(entity_type="user", entity_id=new_user.id)]
    assert actions == ["יצירת חשבון", "איפוס סיסמה"]


def test_changed_selection_is_409(client, as_, klass):
    r = client.post(URL, json={"home_class_ids": [klass["a"]], "expected_count": 5}, headers=as_("sara"))
    assert r.status_code == 409 and r.json()["code"] == "selection_changed"


def test_bad_selection(client, as_, klass):
    assert client.post(f"{URL}/preview", json={"home_class_ids": []}, headers=as_("sara")).status_code == 400
    assert client.post(f"{URL}/preview", json={"home_class_ids": [999999]}, headers=as_("sara")).status_code == 400
    # מי שקיבלה סיסמה ועוד לא נכנסה – עדיין "בלי חשבון פעיל"; אחרי שנכנסה – כבר לא
    body = {"home_class_ids": [klass["a"]], "only_without_account": True}
    note = _create(client, as_, body).json()["notes"][0]
    assert client.post(f"{URL}/preview", json=body, headers=as_("sara")).json()["count"] == 1
    assert _login(client, note["login"], note["temp_password"]).status_code == 200
    assert client.post(f"{URL}/preview", json=body, headers=as_("sara")).json()["count"] == 0
    r = client.post(URL, json={**body, "expected_count": 0}, headers=as_("sara"))
    assert r.status_code == 400


@pytest.mark.parametrize("who,code", [
    ("talmida", 403), ("miriam", 403), ("bracha", 403), ("leah", 403), ("sara", 200), ("rivka", 200),
])
def test_permissions_like_single_reset(client, as_, klass, who, code):
    body = {"home_class_ids": [klass["b"]]}
    assert client.get(f"{URL}/classes", headers=as_(who)).status_code == code
    assert client.post(f"{URL}/preview", json=body, headers=as_(who)).status_code == code
    assert client.post(URL, json={**body, "expected_count": 1}, headers=as_(who)).status_code == code
    assert client.get(f"{URL}/classes").status_code == 401
