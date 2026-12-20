from app.models import Student, StudentStatus, User


def test_login_ok_and_me(client, as_):
    r = client.get("/api/me", headers=as_("miriam"))
    assert r.status_code == 200
    assert "coordinator" in r.json()["roles"]


def test_login_wrong_password(client):
    r = client.post("/api/auth/login", json={"username": "miriam", "password": "nope"})
    assert r.status_code == 401


def test_graduate_cannot_login_and_sees_phone(client, db):
    grad = db.query(Student).filter_by(status=StudentStatus.graduate).first()
    u = db.query(User).filter_by(student_id=grad.id).one()
    from app.seed import PASSWORD
    r = client.post("/api/auth/login", json={"username": u.username, "password": PASSWORD})
    assert r.status_code == 403
    assert "מזכירות" in r.json()["detail"] or any(ch.isdigit() for ch in r.json()["detail"])


def test_role_permissions(client, as_):
    # תלמידה לא רואה מסכי צוות
    assert client.get("/api/debts", headers=as_("talmida")).status_code == 403
    # מרכזת לא מנהלת משתמשות
    assert client.get("/api/admin/users", headers=as_("miriam")).status_code == 403
    # מזכירת-על כן
    assert client.get("/api/admin/users", headers=as_("rivka")).status_code == 200
    # הנהלה: צפייה בלוח, אך לא יצירת אירוע
    assert client.get("/api/calendar/central?start=2026-01-01&end=2026-01-31", headers=as_("hanhala")).status_code == 200
    assert client.post("/api/events", headers=as_("hanhala"), json={}).status_code in (403, 422)


# ---------- משימה 003: משתמשות, תפקידים והתחברות ----------

import bcrypt  # noqa: E402
import pytest  # noqa: E402

from app import seed  # noqa: E402
from app.security import hash_password, needs_rehash, verify_password  # noqa: E402


def _login(client, ident, password=None):
    return client.post("/api/auth/login", json={"username": ident, "password": password or seed.PASSWORD})


def test_passwords_hashed_with_argon2(db):
    h = hash_password("סוד-1234")
    assert h.startswith("$argon2")
    assert verify_password("סוד-1234", h)
    assert not verify_password("סוד-1235", h)
    assert not verify_password("x", "not-a-hash")
    u = db.query(User).filter_by(username="miriam").one()
    assert u.password_hash.startswith("$argon2")


def test_legacy_bcrypt_hash_still_works_and_is_upgraded(client, db):
    u = db.query(User).filter_by(username="student20").one()
    u.password_hash = bcrypt.hashpw(seed.PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()
    db.commit()
    assert needs_rehash(u.password_hash)
    assert _login(client, "student20").status_code == 200
    db.refresh(u)
    assert u.password_hash.startswith("$argon2")
    assert not needs_rehash(u.password_hash)


def test_student_logs_in_with_national_id(client, db):
    u = db.query(User).filter_by(username="talmida").one()
    r = _login(client, u.student.national_id)
    assert r.status_code == 200, r.text
    me = r.json()["user"]
    assert me["roles"] == ["student"]
    assert me["student"]["id"] == u.student_id


def test_staff_logs_in_with_email(client, db):
    u = db.query(User).filter_by(username="sara").one()
    r = _login(client, u.email.upper())  # בלי תלות באותיות גדולות
    assert r.status_code == 200, r.text
    assert "secretary" in r.json()["user"]["roles"]


def test_student_email_is_not_a_login(client, db):
    """תלמידה מתחברת רק עם ת"ז. מייל של תלמידה לא מזהה אותה."""
    u = db.query(User).filter_by(username="talmida").one()
    u.email = "talmida-login@example.org"
    db.commit()
    try:
        assert _login(client, "talmida-login@example.org").status_code == 401
    finally:
        u.email = None
        db.commit()


@pytest.mark.parametrize("ident", ["", "   ", "999999999", "nobody@example.org", "nobody"])
def test_unknown_identifier_rejected(client, ident):
    r = _login(client, ident)
    assert r.status_code == 401
    assert r.json()["detail"] == "פרטי הכניסה או הסיסמה שגויים"


def test_wrong_password_same_message_for_every_identifier(client, db):
    u = db.query(User).filter_by(username="talmida").one()
    for ident in ("miriam", "miriam@example.org", u.student.national_id):
        r = _login(client, ident, "wrong-password")
        assert r.status_code == 401
        assert r.json()["detail"] == "פרטי הכניסה או הסיסמה שגויים"


def test_graduate_cannot_login_with_national_id(client, db):
    grad = db.query(Student).filter_by(status=StudentStatus.graduate).first()
    r = _login(client, grad.national_id)
    assert r.status_code == 403
    assert "token" not in r.json()


def test_token_rejected_after_student_becomes_graduate(client, db):
    u = db.query(User).filter_by(username="student21").one()
    token = _login(client, "student21").json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/me", headers=h).status_code == 200
    u.student.status = StudentStatus.graduate
    db.commit()
    try:
        assert client.get("/api/me", headers=h).status_code == 401
        assert _login(client, "student21").status_code == 403
    finally:
        u.student.status = StudentStatus.active
        db.commit()


def test_inactive_user_cannot_login(client, db):
    u = db.query(User).filter_by(username="dvora").one()
    u.active = False
    db.commit()
    try:
        assert _login(client, "dvora").status_code == 403
    finally:
        u.active = True
        db.commit()


def test_me_requires_login(client):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_me_returns_role_and_scopes(client, as_):
    miriam = client.get("/api/me", headers=as_("miriam")).json()
    assert miriam["roles"] == ["coordinator"]
    assert {s["name"] for s in miriam["specializations"]} == {"חינוך מיוחד"}
    assert {s["name"] for s in miriam["subjects"]} == {"דידקטיקה בחינוך המיוחד", "לקויות למידה"}
    assert all(g["group_type"] == "specialization" for g in miriam["groups"])

    # ברכה: מרכזת עם היקף "כיתות אם ומוסד" (לא תפקיד נפרד)
    bracha = client.get("/api/me", headers=as_("bracha")).json()
    assert bracha["roles"] == ["coordinator"]
    assert "kodesh" in bracha["perms"]
    types = {g["group_type"] for g in bracha["groups"]}
    assert {"home_class", "institution"} <= types

    sara = client.get("/api/me", headers=as_("sara")).json()
    assert sara["roles"] == ["secretary"] and sara["groups"] == [] and sara["subjects"] == []

    student = client.get("/api/me", headers=as_("talmida")).json()
    assert student["roles"] == ["student"] and student["student"]["status"] == "active"
    assert student["groups"] == []


# הרשאות בשרת לכל תפקיד: (נתיב, מי מורשית)
ROLE_MATRIX = {
    "/api/home/coordinator": {"miriam", "bracha", "esther"},
    "/api/home/secretary": {"sara", "rivka", "esther"},
    "/api/admin/users": {"rivka", "hanhala"},  # תפקיד-על (#201)
    "/api/debts": {"miriam", "bracha", "esther", "sara", "rivka", "hanhala"},
    "/api/me/events": {"talmida"},
}
USERS = ["miriam", "bracha", "esther", "sara", "rivka", "hanhala", "talmida"]


@pytest.mark.parametrize("path", list(ROLE_MATRIX))
@pytest.mark.parametrize("who", USERS)
def test_server_permissions_per_role(client, as_, path, who):
    r = client.get(path, headers=as_(who))
    if who in ROLE_MATRIX[path]:
        assert r.status_code == 200, (who, path, r.text)
    else:
        assert r.status_code == 403, (who, path, r.status_code)
