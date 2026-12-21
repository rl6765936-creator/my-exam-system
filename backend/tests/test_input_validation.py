"""QA397 + QA398: אורך מעבר לעמודה וקלט לא תקין בתלמידה, בוגרת ומשתמשת מחזירים 400 בעברית ולא 500 או 200."""
import uuid

import pytest

from app.models import History, Student, User
from app.services.input_rules import GRADUATION_YEAR_MAX, GRADUATION_YEAR_MIN, column_limit, excel_phone
from app.services.util import with_check_digit

SEC, SUPER = "sara", "rivka"


def _nid() -> str:
    return with_check_digit("2" + str(uuid.uuid4().int)[:7])


def _student(**kw):
    return {"first_name": "נועה", "last_name": "בדיקה", "national_id": _nid(), **kw}


def _user(**kw):
    return {"username": "qa397-" + uuid.uuid4().hex[:8], "full_name": "בדיקה", "password": "Temp-12345",
            "roles": ["secretary"], **kw}


def _rejected(r, fragment: str):
    assert r.status_code == 400, r.text
    body = r.json()
    assert body["code"] == "bad_request"
    assert fragment in body["message_he"], body["message_he"]


@pytest.fixture()
def cleanup(db):
    students: list[int] = []
    users: list[str] = []
    yield students, users
    db.rollback()
    for sid in students:
        db.query(History).filter_by(entity_type="student", entity_id=sid).delete()
        s = db.get(Student, sid)
        if s is not None:
            s.specializations = []
            db.flush()
            db.delete(s)
    for name in users:
        u = db.query(User).filter_by(username=name).first()
        if u is not None:
            db.query(History).filter_by(entity_type="user", entity_id=u.id).delete()
            db.delete(u)
    db.commit()


def _count(db, model):
    db.expire_all()
    return db.query(model).count()


# ---------------- QA397: אורך ----------------

LONG_STUDENT = [
    ({"first_name": "x" * 500}, "שם פרטי יכול להכיל עד 100 תווים"),
    ({"last_name": "x" * 101}, "שם משפחה יכול להכיל עד 100 תווים"),
    ({"email": "x" * 300 + "@a.com"}, "כתובת המייל יכול להכיל עד 200 תווים"),
    ({"phone": "0" * 31}, "מספר הטלפון יכול להכיל עד 30 תווים"),
]


def test_limits_come_from_the_columns():
    assert column_limit(Student, "first_name") == 100
    assert column_limit(Student, "email") == 200
    assert column_limit(User, "full_name") == 200


@pytest.mark.parametrize("extra,msg", LONG_STUDENT)
def test_student_too_long_is_400(client, as_, db, extra, msg):
    before = _count(db, Student)
    _rejected(client.post("/api/students", headers=as_(SEC), json=_student(**extra)), msg)
    assert _count(db, Student) == before


@pytest.mark.parametrize("extra,msg", LONG_STUDENT)
def test_student_update_too_long_is_400(client, as_, db, extra, msg):
    sid = db.query(Student).order_by(Student.id).first().id
    _rejected(client.put(f"/api/students/{sid}", headers=as_(SEC), json=_student(**extra)), msg)


def test_graduate_patch_too_long_is_400(client, as_):
    h = as_(SEC)
    _rejected(client.patch("/api/graduates/1", headers=h, json={"email": "x" * 500}), "עד 200 תווים")
    _rejected(client.patch("/api/graduates/1", headers=h, json={"phone": "5" * 300}), "עד 30 תווים")


@pytest.mark.parametrize("extra,msg", [
    ({"full_name": "x" * 500}, "השם המלא יכול להכיל עד 200 תווים"),
    ({"username": "x" * 101}, "שם המשתמשת יכול להכיל עד 100 תווים"),
    ({"email": "x" * 300 + "@a.com"}, "עד 200 תווים"),
    ({"phone": "1" * 40}, "עד 30 תווים"),
])
def test_admin_user_too_long_is_400(client, as_, db, extra, msg):
    before = _count(db, User)
    _rejected(client.post("/api/admin/users", headers=as_(SUPER), json=_user(**extra)), msg)
    assert _count(db, User) == before


# ---------------- QA398: תקינות ----------------

INVALID_STUDENT = [
    ({"email": "bad"}, "כתובת המייל אינה תקינה"),
    ({"email": "a@b"}, "כתובת המייל אינה תקינה"),
    ({"email": "a b@c.com"}, "כתובת המייל אינה תקינה"),
    ({"phone": "abc"}, "מספר הטלפון אינו תקין"),
    ({"phone": "12"}, "מספר הטלפון אינו תקין"),
    ({"first_name": ""}, "יש למלא שם פרטי"),
    ({"first_name": "   "}, "יש למלא שם פרטי"),
    ({"last_name": ""}, "יש למלא שם משפחה"),
    ({"graduation_year": 1900}, "שנת הסיום אינה תקינה"),
    ({"graduation_year": 20250}, "שנת הסיום אינה תקינה"),
]


@pytest.mark.parametrize("extra,msg", INVALID_STUDENT)
def test_student_create_invalid_is_400(client, as_, db, extra, msg):
    before = _count(db, Student)
    _rejected(client.post("/api/students", headers=as_(SEC), json=_student(**extra)), msg)
    assert _count(db, Student) == before


@pytest.mark.parametrize("extra,msg", INVALID_STUDENT)
def test_student_update_invalid_is_400(client, as_, db, extra, msg):
    s = db.query(Student).order_by(Student.id).first()
    sid, first = s.id, s.first_name
    _rejected(client.put(f"/api/students/{sid}", headers=as_(SEC), json=_student(**extra)), msg)
    db.expire_all()
    assert db.get(Student, sid).first_name == first


def test_student_valid_values_are_saved_clean(client, as_, cleanup):
    students, _ = cleanup
    body = _student(first_name="  נועה ", email=" Noa@Example.com ", phone=" 050-123 4567 ",
                    graduation_year=GRADUATION_YEAR_MIN)
    r = client.post("/api/students", headers=as_(SEC), json=body)
    assert r.status_code == 200, r.text
    students.append(r.json()["id"])
    assert r.json()["first_name"] == "נועה"
    assert r.json()["email"] == "Noa@Example.com" and r.json()["phone"] == "050-123 4567"
    assert r.json()["graduation_year"] == GRADUATION_YEAR_MIN


def test_student_empty_contact_and_year_are_allowed(client, as_, cleanup):
    """הלקוח שולח מחרוזת ריקה לשדה שלא מולא: נשמר כ"אין", לא שגיאה."""
    students, _ = cleanup
    r = client.post("/api/students", headers=as_(SEC), json=_student(email="", phone="", graduation_year=None))
    assert r.status_code == 200, r.text
    students.append(r.json()["id"])
    assert r.json()["email"] is None and r.json()["phone"] is None
    r2 = client.put(f"/api/students/{r.json()['id']}", headers=as_(SEC),
                    json=_student(national_id=r.json()["national_id"], graduation_year=GRADUATION_YEAR_MAX))
    assert r2.status_code == 200, r2.text


def test_graduate_patch_invalid_contact_is_400(client, as_):
    h = as_(SEC)
    for body, msg in [({"email": "not-an-email"}, "כתובת המייל אינה תקינה"), ({"phone": "abc"}, "מספר הטלפון אינו תקין")]:
        _rejected(client.patch("/api/graduates/1", headers=h, json=body), msg)


@pytest.mark.parametrize("extra,msg", [
    ({"roles": ["bogus"]}, "התפקיד \"bogus\" אינו מוכר"),
    ({"roles": []}, "יש לבחור לפחות תפקיד אחד"),
    ({"roles": ["student"]}, "יש לבחור לפחות תפקיד אחד"),
    ({"roles": ["secretary", "bogus"]}, "אינו מוכר"),
    ({"perms": ["nope"]}, "ההרשאה \"nope\" אינו מוכר"),
    ({"email": "bad"}, "כתובת המייל אינה תקינה"),
    ({"phone": "abc"}, "מספר הטלפון אינו תקין"),
    ({"full_name": " "}, "יש למלא שם מלא"),
    ({"username": ""}, "יש למלא שם משתמשת"),
])
def test_admin_user_invalid_is_400(client, as_, db, extra, msg):
    before = _count(db, User)
    _rejected(client.post("/api/admin/users", headers=as_(SUPER), json=_user(**extra)), msg)
    assert _count(db, User) == before


def test_admin_user_update_invalid_roles_is_400(client, as_, db):
    uid = db.query(User).filter_by(username="sara").one().id
    r = client.put(f"/api/admin/users/{uid}", headers=as_(SUPER), json=_user(roles=["bogus"]))
    _rejected(r, "אינו מוכר")
    db.expire_all()
    assert db.get(User, uid).roles == ["secretary"]


def test_retired_roles_are_ignored_but_need_a_real_one(client, as_, db):
    """super_secretary ו-management הוסרו (החלטה 800) ונזרקים בשקט. אם לא נשאר תפקיד אמיתי: שגיאה."""
    _rejected(client.post("/api/admin/users", headers=as_(SUPER), json=_user(roles=["management"])),
              "יש לבחור לפחות תפקיד אחד")


def test_admin_user_valid_is_created(client, as_, cleanup):
    _, users = cleanup
    body = _user(email="", phone="", roles=["secretary", "student"])
    users.append(body["username"])
    r = client.post("/api/admin/users", headers=as_(SUPER), json=body)
    assert r.status_code == 200, r.text
    assert r.json()["roles"] == ["secretary"] and r.json()["email"] is None


def test_other_validation_errors_stay_422(client, as_):
    r = client.post("/api/students", headers=as_(SEC), json={"last_name": "x"})
    assert r.status_code == 422 and r.json()["code"] == "validation_error"


@pytest.mark.parametrize("raw,expected", [
    (501234567, "0501234567"),  # תא מספר: ה-0 נעלם באקסל
    (501234567.0, "0501234567"),  # float שלם, בלי ‎.0
    (21234567, "021234567"),  # נייח, 8 ספרות
    ("50-123 4567", "050-123 4567"),  # טקסט: מקפים ורווחים נשארים, רק ה-0 נוסף
    ("0501234567", "0501234567"),  # כבר עם 0
    ("+972501234567", "+972501234567"),  # קידומת בינלאומית – לא נוגעים
    ("1234567", "1234567"),  # 7 ספרות – לא נוגעים (optional_phone בודקת)
    ("1700500600", "1700500600"),  # 10 ספרות – לא נוגעים
    (None, ""),
    ("", ""),
])
def test_excel_phone_restores_leading_zero(raw, expected):
    assert excel_phone(raw) == expected
