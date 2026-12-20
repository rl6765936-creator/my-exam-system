"""OPS3 (#396): פקודה חד-פעמית ליצירת מזכירת-על ראשונה בייצור."""
import pytest

from app import create_first_admin as cfa
from app.models import History, Role, User

FIRST = "first_admin_ops3"
SUPER = Role.super_role.value


@pytest.fixture()
def no_super(db):
    """מדמה מסד ייצור בלי מזכירת-על: מורידה זמנית את תפקיד-העל ממשתמשות הדמו ומחזירה בסוף."""
    saved = {u.id: list(u.roles) for u in db.query(User).all() if SUPER in (u.roles or [])}
    for uid in saved:
        db.get(User, uid).roles = []
    db.commit()
    yield
    db.rollback()
    for u in db.query(User).filter(User.username == FIRST).all():
        db.query(History).filter_by(entity_type="user", entity_id=u.id).delete()
        db.delete(u)
    db.flush()
    for uid, roles in saved.items():
        db.get(User, uid).roles = roles
    db.commit()


def _login(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def test_refuses_when_super_role_exists(db, capsys):
    before = db.query(User).count()
    assert cfa.main(["--username", FIRST, "--name", "בדיקה"]) == cfa.EXIT_REFUSED
    assert "כבר קיימת" in capsys.readouterr().err
    assert db.query(User).count() == before
    assert db.query(User).filter_by(username=FIRST).count() == 0


def test_creates_with_random_temp_password_shown_once(no_super, db, client, capsys, monkeypatch, caplog):
    monkeypatch.delenv(cfa.PASSWORD_ENV, raising=False)
    caplog.set_level("DEBUG")
    assert cfa.main(["--username", FIRST, "--name", "מזכירה ראשונה"]) == 0
    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if ln.startswith("סיסמה זמנית"))
    pw = line.split(": ", 1)[1].strip()
    assert len(pw) >= 16
    assert pw not in caplog.text
    db.expire_all()
    u = db.query(User).filter_by(username=FIRST).one()
    assert set(u.roles) == {SUPER, Role.secretary.value} and u.must_change_password is True and u.active
    assert pw not in u.password_hash
    assert pw not in str(db.query(History).filter_by(entity_type="user", entity_id=u.id).all()[0].new_value)
    # כניסה ראשונה: רק "מי אני" והחלפת סיסמה, עד שמחליפות
    r = _login(client, FIRST, pw)
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is True
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/me", headers=h).status_code == 200
    blocked = client.get("/api/students", headers=h)
    assert blocked.status_code == 403 and blocked.json()["code"] == "password_change_required"
    r = client.post("/api/auth/change-password", headers=h, json={"current_password": pw, "new_password": "My-new-pass-396"})
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is False
    assert client.get("/api/students", headers=h).status_code == 200


def test_rerun_refuses_and_creates_nothing(no_super, db, capsys, monkeypatch):
    monkeypatch.delenv(cfa.PASSWORD_ENV, raising=False)
    assert cfa.main(["--username", FIRST, "--name", "א"]) == 0
    assert cfa.main(["--username", FIRST + "2", "--name", "ב"]) == cfa.EXIT_REFUSED
    db.expire_all()
    assert db.query(User).filter_by(username=FIRST + "2").count() == 0


def test_password_from_env_is_not_printed(no_super, db, client, capsys, monkeypatch):
    monkeypatch.setenv(cfa.PASSWORD_ENV, "Env-temp-pass-396")
    assert cfa.main(["--username", FIRST, "--name", "א", "--email", "first.ops3@example.org"]) == 0
    out = capsys.readouterr().out
    assert "Env-temp-pass-396" not in out and cfa.PASSWORD_ENV in out
    r = _login(client, FIRST, "Env-temp-pass-396")
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is True


def test_weak_env_password_rejected(no_super, db, capsys, monkeypatch):
    monkeypatch.setenv(cfa.PASSWORD_ENV, "short")
    assert cfa.main(["--username", FIRST, "--name", "א"]) == cfa.EXIT_INVALID
    assert db.query(User).filter_by(username=FIRST).count() == 0


def test_taken_username_and_blank_fields(no_super, db, capsys, monkeypatch):
    monkeypatch.delenv(cfa.PASSWORD_ENV, raising=False)
    assert cfa.main(["--username", "sara", "--name", "א"]) == cfa.EXIT_INVALID
    assert cfa.main(["--username", " ", "--name", "א"]) == cfa.EXIT_INVALID
